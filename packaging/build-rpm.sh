#!/bin/bash
# Build the RPM inside a Fedora container. Run from the repo root.
set -euo pipefail
V=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' caracal/__init__.py)
N=$(sed -n 's/^Name:[[:space:]]*//p' packaging/caracal.spec)
echo "keepcache=True" >> /etc/dnf/dnf.conf
dnf -y -q install rpm-build make tar gzip
mkdir -p ~/rpmbuild/SOURCES dist
tar --exclude=./.git --exclude=./dist --exclude=./.cache \
    --transform="s,^\.,$N-$V," -czf ~/rpmbuild/SOURCES/$N-$V.tar.gz .
rpmbuild -bb packaging/caracal.spec
cp ~/rpmbuild/RPMS/noarch/$N-$V-*.noarch.rpm dist/
chmod -R a+rX /var/cache/dnf || true
# Smoke test: install the package we just built (pulls in PySide6 etc.) and start the app
# offscreen with fake drives. A version that can't start never gets published.
if [ "${SKIP_SMOKE:-}" != "1" ]; then
    dnf -y -q install ./dist/$N-$V-*.noarch.rpm
    chmod -R a+rX /var/cache/dnf || true
    QT_QPA_PLATFORM=offscreen timeout 300 python3 -W ignore packaging/smoke-test.py --installed
fi
