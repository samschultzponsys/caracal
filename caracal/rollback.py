# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Go back to an earlier version: the package the updater kept from before the last update
(~/.cache/caracal/rollback/), or that version's release download, checked against its
SHA256SUMS and installed through the helper as a downgrade."""

import json
import os

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from caracal import updater
from caracal.helper_client import HelperClient

MAX = 100 * 1024 * 1024


def folder():
    return os.path.join(updater.cache_dir(), "rollback")


def urls(version, kind):
    """(name, package url, SHA256SUMS url) of a release, without asking the GitHub API."""
    name = updater.package_name(kind, version)
    if not name:
        return None
    base = "https://github.com/%s/releases/download/v%s/" % (updater.REPO, version)
    return name, base + name, base + "SHA256SUMS"


def kept():
    """{"version", "path", "sha256"} of the package kept from before the last update."""
    try:
        with open(os.path.join(folder(), "kept.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not os.path.isfile(str(data.get("path", ""))):
        return None
    if updater.sha256_file(data["path"]) != data.get("sha256"):
        return None
    return data


def keep(version, name, data, sha256):
    """Store a package (bytes) as the one to go back to; replaces any older one."""
    os.makedirs(folder(), exist_ok=True)
    for old in os.listdir(folder()):
        try:
            os.unlink(os.path.join(folder(), old))
        except OSError:
            pass
    path = os.path.join(folder(), name)
    with open(path, "wb") as fh:
        fh.write(data)
    with open(os.path.join(folder(), "kept.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": version, "path": path, "sha256": sha256}, fh)
    return path


def available(version=None):
    """The version Caracal can go back to: the kept package's, else `version` (fetched)."""
    k = kept()
    if k and (version is None or k["version"] == version):
        return k["version"]
    return version or ""


class Fetcher(QObject):
    """Download one release's package and verify it. done(ok, path-or-error, sha256)."""
    done = Signal(bool, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nam = QNetworkAccessManager(self)

    def _req(self, url):
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.UserAgentHeader, updater.USER_AGENT)
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.NoLessSafeRedirectPolicy)
        req.setTransferTimeout(60000)
        return req

    def fetch(self, version, kind, store=True):
        u = urls(version, kind)
        if not u:
            self.done.emit(False, "Caracal wasn't installed from a package.", "")
            return
        name, pkg_url, sums_url = u
        r = self.nam.get(self._req(sums_url))
        r.finished.connect(lambda: self._sums(r, version, name, pkg_url, store))

    def _sums(self, r, version, name, pkg_url, store):
        ok = r.error() == QNetworkReply.NoError
        text = bytes(r.readAll()).decode("utf-8", "replace")
        err = r.errorString()
        r.deleteLater()
        expected = updater.parse_sha256sums(text).get(name) if ok else None
        if not expected:
            self.done.emit(False, "Could not get Caracal %s's checksums: %s"
                           % (version, err if not ok else "no entry for " + name), "")
            return
        r2 = self.nam.get(self._req(pkg_url))
        r2.finished.connect(lambda: self._pkg(r2, version, name, expected, store))

    def _pkg(self, r, version, name, expected, store):
        ok = r.error() == QNetworkReply.NoError
        data = bytes(r.readAll())
        err = r.errorString()
        r.deleteLater()
        if not ok:
            self.done.emit(False, "Could not download Caracal %s: %s" % (version, err), "")
            return
        import hashlib
        actual = hashlib.sha256(data).hexdigest()
        if len(data) > MAX or actual != expected:
            self.done.emit(False, "The download of Caracal %s didn't match its checksum."
                           % version, "")
            return
        try:
            if store:
                path = keep(version, name, data, actual)
            else:
                path = os.path.join(updater.cache_dir(), name)
                with open(path, "wb") as fh:
                    fh.write(data)
        except OSError as exc:
            self.done.emit(False, "Could not save the download: %s" % exc, "")
            return
        self.done.emit(True, path, actual)


class Rollback(QObject):
    """Fetch (unless kept) and install `version` as a downgrade. finished(ok, message)."""
    finished = Signal(bool, str)
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.helper = HelperClient(self)
        self.helper.finished.connect(self._installed)
        self.fetcher = Fetcher(self)
        self.fetcher.done.connect(self._fetched)
        self.version = ""

    def start(self, version):
        self.version = version
        kind = updater.install_kind()
        if not kind:
            self.finished.emit(False, "Caracal wasn't installed from a package, so it can't "
                                      "go back to another version by itself.")
            return
        k = kept()
        if k and k["version"] == version:
            self._fetched(True, k["path"], k["sha256"])
            return
        self.status.emit("Downloading Caracal %s…" % version)
        self.fetcher.fetch(version, kind)

    def _fetched(self, ok, path, sha):
        if not ok:
            self.finished.emit(False, path)
            return
        self.status.emit("Installing Caracal %s…" % self.version)
        self.helper.run("install-update", {"path": path, "sha256": sha, "downgrade": True})

    def _installed(self, ok, err, _reply):
        self.finished.emit(ok, err if not ok else "Caracal %s is installed." % self.version)
