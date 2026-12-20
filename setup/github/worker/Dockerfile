# The sandbox Claude Code works on issues in. It sees only a throwaway copy of the repo (/work); Claude Code itself is
# mounted read-only from the host. Python for the tests, ripgrep for searching. Runs as uid 1000, no capabilities.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends ripgrep ca-certificates && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir pyyaml==6.0.3 \
 && useradd -u 1000 -M -d /home/worker worker
USER 1000:1000
