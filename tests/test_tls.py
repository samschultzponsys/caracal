# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""HTTPS checks: certificates browsers accept work, wrong ones still don't."""
import datetime
import os
import shutil
import socket
import ssl
import tempfile
import threading
import unittest

from caracal import tls

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
except ImportError:
    raise unittest.SkipTest("needs cryptography")


class ContextTest(unittest.TestCase):
    """A certificate the way firewalls and antivirus programs make them: no Authority Key
    Identifier."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        ca_key, key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
        ca = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Firewall CA")])
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "share.test")])
        now = datetime.datetime.now(datetime.timezone.utc)

        def make(subject, pub, ext):
            b = x509.CertificateBuilder().subject_name(subject).issuer_name(ca).public_key(
                pub).serial_number(x509.random_serial_number()).not_valid_before(
                now - datetime.timedelta(1)).not_valid_after(now + datetime.timedelta(9))
            for e, critical in ext:
                b = b.add_extension(e, critical)
            return b.sign(ca_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
        self.ca = make(ca, ca_key.public_key(), [
            (x509.BasicConstraints(True, None), True),
            (x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)])
        self.pem = os.path.join(self.tmp, "c.pem")
        with open(self.pem, "wb") as fh:
            fh.write(make(name, key.public_key(),
                          [(x509.SubjectAlternativeName([x509.DNSName("share.test")]), False)]))
            fh.write(key.private_bytes(serialization.Encoding.PEM,
                                       serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))

    def shake(self, ctx, name="share.test"):
        srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv.load_cert_chain(self.pem)
        a, b = socket.socketpair()

        def serve():
            try:
                srv.wrap_socket(b, server_side=True).close()
            except OSError:
                b.close()
        t = threading.Thread(target=serve)
        t.start()
        try:
            with ctx.wrap_socket(a, server_hostname=name):
                pass
        finally:
            a.close()
            t.join(10)

    def trusting(self, ctx):
        ctx.load_verify_locations(cadata=self.ca.decode())
        return ctx

    def test_missing_identifier_is_fine(self):
        self.shake(self.trusting(tls.context()))

    def test_wrong_name_or_unknown_authority_is_not(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.shake(self.trusting(tls.context()), "other.test")
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.shake(tls.context())

    @unittest.skipUnless(ssl.create_default_context().verify_flags & ssl.VERIFY_X509_STRICT,
                         "this Python isn't strict")
    def test_python_alone_refuses_it(self):
        with self.assertRaisesRegex(ssl.SSLCertVerificationError, "Authority Key"):
            self.shake(self.trusting(ssl.create_default_context()))
