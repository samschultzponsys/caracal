# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""HTTPS certificate checking for Python's own connections."""

import ssl


def context():
    """Checks certificates like browsers and curl do: a trusted authority, the right name, in
    date. Python 3.13+ also refuses ones that leave out optional fields ("Missing Authority Key
    Identifier"), which certificates from company firewalls and antivirus programs often do."""
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    return ctx
