# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""pytest only (CI uses unittest): after each test module, let Qt finish deleting the
windows and dialogs it closed (deleteLater / WA_DeleteOnClose) while their parents still
exist, then collect Python's garbage. Without this, a later module's event loop could run
those deletes after the garbage collector had freed a parent, and crash the run."""
import gc

import pytest


@pytest.fixture(autouse=True, scope="module")
def _flush_qt_deletes():
    yield
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
    except ImportError:
        return
    if QCoreApplication.instance() is None:
        return
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QCoreApplication.processEvents()
        gc.collect()
