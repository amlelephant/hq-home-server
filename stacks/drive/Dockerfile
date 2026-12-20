# The file server behind the hq drive: Samba from Debian, nothing else. Built on hq (hq-drive:1).
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747
RUN apt-get update && apt-get install -y --no-install-recommends samba smbclient \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd -g 1000 aiden && useradd -u 1000 -g 1000 -M -d /nonexistent -s /usr/sbin/nologin aiden
CMD ["smbd", "--foreground", "--no-process-group", "--debug-stdout"]
