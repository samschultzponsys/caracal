# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Installing an update on Windows: the downloaded, checksum-verified setup program runs
silently for this user (no admin prompt), replaces Caracal's files, fixes the Start menu
and startup shortcuts, removes the old version and starts the new one. No Qt imports."""

import os
import subprocess

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def installer_args(path):
    # Setup closes the running Caracal, replaces the folder and starts it again ([Run])
    return [path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]


def run_installer(path):
    if not os.path.isfile(path):
        raise OSError("The downloaded installer is missing.")
    subprocess.Popen(installer_args(path), close_fds=True,
                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
