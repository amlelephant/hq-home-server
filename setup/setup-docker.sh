#!/usr/bin/env bash
# hq Phase 1 step 4: Docker Engine + NVIDIA Container Toolkit.
# Safe to re-run. Does not touch ufw, SSH, netplan, Tailscale or disks.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with: sudo bash $0"; exit 1; }
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=l   # list services needing a restart, don't restart them
T=$(mktemp -d)
trap 'rm -rf "${T:?}"' EXIT

fetch_key() { # url, expected fingerprint, output file
  curl -fsSL "$1" -o "$3"
  local got
  got=$(gpg --show-keys --with-colons "$3" 2>/dev/null |
    awk -F: '$1=="pub"{p=1} $1=="fpr"&&p{print $10; p=0}')
  [ "$got" = "$2" ] || { echo "unexpected signing key from $1"; exit 1; }
}

echo "== signing keys and repos"
fetch_key https://download.docker.com/linux/ubuntu/gpg \
  9DC858229FC7DD38854AE2D88D81803C0EBFCD88 "$T/docker.asc"
fetch_key https://nvidia.github.io/libnvidia-container/gpgkey \
  C95B321B61E88C1809C4F759DDCAE044F796ECB0 "$T/nvidia.asc"
install -d -m 755 /etc/apt/keyrings /etc/docker
install -m 644 "$T/docker.asc" /etc/apt/keyrings/docker.asc
install -m 644 "$T/nvidia.asc" /etc/apt/keyrings/nvidia.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu resolute stable" \
  > /etc/apt/sources.list.d/docker.list
echo "deb [signed-by=/etc/apt/keyrings/nvidia.asc] https://nvidia.github.io/libnvidia-container/stable/deb/amd64 /" \
  > /etc/apt/sources.list.d/nvidia-container-toolkit.list

echo "== daemon config"
# Ports published without an IP go to 127.0.0.1, on the default and compose networks.
if [ ! -e /etc/docker/daemon.json ]; then
  cat > /etc/docker/daemon.json <<'J'
{
  "ip": "127.0.0.1",
  "default-network-opts": {
    "bridge": { "com.docker.network.bridge.host_binding_ipv4": "127.0.0.1" }
  },
  "log-driver": "local"
}
J
fi
# Docker starts before the Tailscale IP exists, so allow binding to it early.
echo "net.ipv4.ip_nonlocal_bind = 1" > /etc/sysctl.d/90-hq-docker.conf
sysctl -p /etc/sysctl.d/90-hq-docker.conf

echo "== install"
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin nvidia-container-toolkit
nvidia-ctk runtime configure --runtime=docker
systemctl enable docker containerd
systemctl restart docker

echo "== test 1: CUDA inside a container"
docker run --rm -i --gpus all python:3-slim python - <<'P'
import ctypes as c
cu = c.CDLL("libcuda.so.1")
def ok(r, what):
    if r: raise SystemExit(f"FAIL {what}: CUDA error {r}")
ok(cu.cuInit(0), "init")
d, ctx, mem, name = c.c_int(), c.c_void_p(), c.c_uint64(), c.create_string_buffer(100)
ok(cu.cuDeviceGet(c.byref(d), 0), "device")
ok(cu.cuDeviceGetName(name, 100, d), "name")
ok(cu.cuCtxCreate_v2(c.byref(ctx), 0, d), "context")
ok(cu.cuMemAlloc_v2(c.byref(mem), c.c_size_t(1 << 30)), "allocate 1 GiB")
ok(cu.cuMemFree_v2(mem), "free")
print("PASS CUDA:", name.value.decode(), "(allocated 1 GiB)")
P

echo "== test 2: ports published without an IP stay on localhost"
check_bind() { # network
  local id ports
  id=$(docker run -d --rm --network "$1" -p 8000 python:3-slim python -m http.server)
  ports=$(docker port "$id" 8000)
  docker stop -t 1 "$id" >/dev/null
  if grep -qv '^127\.0\.0\.1:' <<<"$ports"; then
    echo "FAIL $1 network published on: $ports"; return 1
  fi
  echo "PASS $1 network: $ports"
}
check_bind bridge
docker network inspect hq-bindtest >/dev/null 2>&1 || docker network create hq-bindtest >/dev/null
check_bind hq-bindtest
docker network rm hq-bindtest >/dev/null

echo "== all done"
