# Caracal Share: built by GitHub Actions (.github/workflows/release.yml), published to
# ghcr.io/samschultzponsys/caracal-share. Alpine's Python and one file.
FROM alpine:3.23
LABEL org.opencontainers.image.source="https://github.com/samschultzponsys/caracal" \
      org.opencontainers.image.description="Caracal Share: one-time download links for Caracal" \
      org.opencontainers.image.licenses="Apache-2.0"
RUN apk add --no-cache python3 py3-cryptography \
 && rm -rf /usr/lib/python3*/ensurepip /usr/lib/python3*/idlelib /usr/lib/python3*/pydoc_data \
 && find /usr/lib/python3* -name __pycache__ -prune -exec rm -rf {} +
COPY server/share/server.py LICENSE NOTICE /app/
RUN python3 -m compileall -q /app && python3 /app/server.py --selftest
EXPOSE 8080
STOPSIGNAL SIGINT
CMD ["python3", "-u", "/app/server.py"]
