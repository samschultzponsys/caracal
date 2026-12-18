# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The search index's own process. Building an index means reading every folder of a drive
and writing it to SQLite: in Caracal's own process that competed with the window for
Python's single interpreter lock (and so slowed down opening folders). The index manager
now starts this worker process and hands it one job at a time; it runs at a lower
priority, reads several folders at once, and reports progress back.

Started as `python3 -m caracal.index_worker ADDRESS` (Caracal.exe --index-worker ADDRESS on
Windows), with the connection's key in $CARACAL_INDEX_KEY. Messages (pickled, over a local
socket / named pipe that only this user can open):

  to the worker:   ("job", id, job)  ("stop", id)  ("busy", seconds)  ("quit",)
  from it:         ("progress", info)  ("done", id, changes)  ("error", id, kind, text)
                   kind: "stopped" | "oserror" | "other"

No Qt imports."""

import os
import subprocess
import sys
import threading
import time
from multiprocessing.connection import Client, Listener

from caracal import crawler, threads

KEY_ENV = "CARACAL_INDEX_KEY"
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def run_job(job, should_stop, progress):
    """Run one crawl job (here or in the worker process). Returns the number of changes."""
    threads.yield_to_user = bool(job.get("yield", True))
    c = crawler.Crawler(job["db"], job["drive"], job["name"], job["mount"],
                        should_stop=should_stop, progress=progress,
                        skip_system=job.get("skip_system", True),
                        workers=job.get("workers", 1))
    kind = job["kind"]
    changes = 0
    if kind == "dirs":
        if job.get("rels"):
            c.sync_dirs(job["rels"])
    elif kind in ("scan", "full"):
        changes = c.scan(full=(kind == "full"))
    if job.get("content_max") is not None and kind in ("scan", "full", "dirs", "content"):
        c.index_contents(job["content_max"])
    return changes


# -- the index manager's side ------------------------------------------------------------

def command(address):
    if getattr(sys, "frozen", False):
        return [sys.executable, "--index-worker", address]
    return [sys.executable, "-m", "caracal.index_worker", address]


class WorkerProcess:
    """The worker process, started on first use and again if it ever exits."""

    def __init__(self, start_timeout=30):
        self.proc = None
        self.conn = None
        self.start_timeout = start_timeout
        self._send_lock = threading.Lock()
        self._job = 0
        self._busy_sent = 0.0

    def alive(self):
        return self.proc is not None and self.proc.poll() is None and self.conn is not None

    def start(self):
        self.close()
        key = os.urandom(32)
        listener = Listener(authkey=key)
        env = dict(os.environ)
        env[KEY_ENV] = key.hex()
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env["PYTHONPATH"] = os.pathsep.join([here] + ([env["PYTHONPATH"]]
                                                      if env.get("PYTHONPATH") else []))
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
        else:
            kw["start_new_session"] = True     # Ctrl+C in a terminal stops Caracal, not it
        self.proc = subprocess.Popen(command(listener.address), env=env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, close_fds=True, **kw)
        got = {}

        def accept():
            try:
                got["conn"] = listener.accept()
            except Exception as exc:  # noqa: BLE001
                got["error"] = exc
        t = threading.Thread(target=accept, daemon=True)
        t.start()
        t.join(self.start_timeout)
        try:
            listener.close()
        except OSError:
            pass
        if "conn" not in got:
            self.close()
            raise OSError("The index worker didn't start (%s)." % got.get("error", "timed out"))
        self.conn = got["conn"]

    def _send(self, msg):
        with self._send_lock:
            self.conn.send(msg)

    def busy(self, seconds):
        """A folder is being opened in Caracal: the worker pauses too."""
        deadline = time.monotonic() + seconds
        if not self.alive() or deadline - self._busy_sent < 0.5:
            return
        self._busy_sent = deadline
        try:
            self._send(("busy", seconds))
        except (OSError, EOFError, ValueError):
            pass

    def run(self, job, should_stop, progress):
        """Run job in the worker; progress(**info) as it goes. Returns the changes, raises
        crawler.Stopped when stopped, OSError for an unreachable drive or a lost worker."""
        if not self.alive():
            self.start()
        self._job += 1
        jid = self._job
        self._send(("job", jid, job))
        stop_sent = False
        while True:
            if should_stop() and not stop_sent:
                stop_sent = True
                try:
                    self._send(("stop", jid))
                except (OSError, EOFError, ValueError):
                    pass
            try:
                ready = self.conn.poll(0.25)
                msg = self.conn.recv() if ready else None
            except (OSError, EOFError):
                self.close()
                raise OSError("The index worker stopped unexpectedly.")
            if msg is None:
                if self.proc.poll() is not None:
                    self.close()
                    raise OSError("The index worker stopped unexpectedly.")
                continue
            if msg[0] == "progress":
                progress(**msg[1])
            elif msg[0] == "done" and msg[1] == jid:
                return msg[2]
            elif msg[0] == "error" and msg[1] == jid:
                if msg[2] == "stopped":
                    raise crawler.Stopped()
                if msg[2] == "oserror":
                    raise OSError(msg[3])
                raise RuntimeError(msg[3])

    def close(self):
        if self.conn is not None:
            try:
                self._send(("quit",))
            except (OSError, EOFError, ValueError):
                pass
        if self.proc is not None:
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        if self.conn is not None:
            try:
                self.conn.close()
            except OSError:
                pass
        self.proc = None
        self.conn = None


# -- the worker's side ----------------------------------------------------------------------

def _lower_priority():
    try:
        if sys.platform == "win32":
            return                              # started BELOW_NORMAL by the manager
        os.nice(10)
        subprocess.run(["ionice", "-c2", "-n7", "-p", str(os.getpid())],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv=None):
    import queue
    argv = sys.argv if argv is None else argv
    address = argv[-1]
    key = bytes.fromhex(os.environ.pop(KEY_ENV, ""))
    _lower_priority()
    conn = Client(address, authkey=key)
    lock = threading.Lock()
    jobs = queue.Queue()
    current = {"id": None}
    stop = threading.Event()
    stopped = set()          # jobs asked to stop (maybe before they started)

    def send(msg):
        with lock:
            conn.send(msg)

    def read():
        while True:
            try:
                msg = conn.recv()
            except (OSError, EOFError):
                stop.set()
                jobs.put(None)
                return
            if msg[0] == "job":
                jobs.put(msg)
            elif msg[0] == "stop":
                stopped.add(msg[1])
                if msg[1] == current["id"]:
                    stop.set()
            elif msg[0] == "busy":
                threads.user_busy(msg[1])
            elif msg[0] == "quit":
                stop.set()
                jobs.put(None)
                return
    threading.Thread(target=read, daemon=True).start()
    while True:
        msg = jobs.get()
        if msg is None:
            break
        _tag, jid, job = msg
        current["id"] = jid
        stop.clear()
        if jid in stopped:
            stop.set()
        try:
            changes = run_job(job, stop.is_set,
                              lambda **info: send(("progress", info)))
            send(("done", jid, changes))
        except crawler.Stopped:
            send(("error", jid, "stopped", ""))
        except OSError as exc:
            send(("error", jid, "oserror", exc.strerror or str(exc)))
        except Exception as exc:  # noqa: BLE001 - reported, the worker keeps going
            send(("error", jid, "other", "%s: %s" % (type(exc).__name__, exc)))
        finally:
            current["id"] = None
    try:
        conn.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
