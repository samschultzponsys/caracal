# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import sys

from caracal.win import boot

boot.setup()

from caracal.win.app import main  # noqa: E402

sys.exit(main())
