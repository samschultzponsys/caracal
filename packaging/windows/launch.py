# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""PyInstaller entry point for Caracal.exe (same as `python -m caracal.win`)."""
import sys

from caracal.win import boot

boot.setup()

if "--index-worker" in sys.argv:         # the search index's own process (index_worker)
    from caracal import index_worker
    sys.exit(index_worker.main())

from caracal.win.app import main  # noqa: E402

sys.exit(main())
