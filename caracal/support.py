# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Help → Copy support info: what a bug report needs, without secrets. Server names,
addresses, user names and paths are left out; drives are described by kind and state."""

import shutil
import subprocess

from caracal import crashlog, features


def _version(cmd):
    exe = shutil.which(cmd[0])
    if not exe:
        return "not installed"
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "?"
    line = (out.stdout or out.stderr).strip().splitlines()
    return line[0][:80] if line else "?"


def collect(drives=(), locations=(), settings=None, crash_lines=60):
    from caracal import updater
    lines = [crashlog.system_summary(),
             "Installed from: %s" % (updater.install_kind() or "source"),
             "rclone: %s" % _version(["rclone", "version"]),
             "sshfs: %s" % _version(["sshfs", "--version"]),
             "mount.cifs: %s" % _version(["mount.cifs", "-V"]),
             ""]
    lines.append("Network drives (%d):" % len(drives))
    for d in drives:
        lines.append("  - %s, %s" % (getattr(d, "kind", "?"), getattr(d, "state", "?")))
    lines.append("Locations (%d):" % len(locations))
    for l_ in locations:
        spec = getattr(l_, "spec", {})
        extra = spec.get("product") or spec.get("vendor") or ""
        lines.append("  - %s%s, %s%s" % (getattr(l_, "kind", "?"), " (%s)" % extra if extra else "",
                                         getattr(l_, "state", "?"),
                                         ", files on demand" if spec.get("vfs_full") else ""))
    off = [f.title for f in features.FEATURES if not features.on(f.key, settings)]
    lines.append("Features switched off (%d): %s" % (len(off), "; ".join(off) or "none"))
    recent = crashlog.recent(3)
    if recent:
        lines.append("")
        lines.append("Recent errors:")
        for path, _t in recent[:1]:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    body = fh.read().split("\n\n", 1)[-1]
            except OSError:
                continue
            lines += ["  " + l for l in body.strip().splitlines()[-crash_lines:]]
        if len(recent) > 1:
            lines.append("  (%d more in %s)" % (len(recent) - 1, crashlog.crash_dir()))
    from caracal import hangwatch
    stutters = hangwatch.recent_stutters(5)
    if stutters:
        lines += ["", "Recent stutters (Record short stutters is on):"]
        lines += ["  " + l for l in stutters.strip().splitlines()[-200:]]
    return redact("\n".join(lines))


def redact(text):
    """Drop the home folder and user name from paths in tracebacks."""
    import os
    import re
    home = os.path.expanduser("~")
    if home and home != "/":
        text = text.replace(home, "~")
    user = os.environ.get("USER") or ""
    if len(user) > 2:
        text = re.sub(r"\b%s\b" % re.escape(user), "<user>", text)
    return text
