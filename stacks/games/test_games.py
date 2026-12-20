"""The game servers' switch, idle shutoff and Minecraft player count, on temp folders with fakes. No Docker, no network
beyond localhost.

    cd stacks/games && python3 test_games.py
"""
import sys; sys.dont_write_bytecode = True  # noqa: E702
import importlib.machinery
import importlib.util
import json
import os
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
failed = []


def check(name, ok):
    print("ok  " if ok else "FAIL", name)
    if not ok:
        failed.append(name)


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# ---- the idle rules ----
idle = load("idle", HERE / "hq-game-idle")
now = 1_000_000.0
MC, SF = idle.GAMES["minecraft"], idle.GAMES["satisfactory"]
state, off = idle.check("minecraft", MC, now, 5000, 0, {})
check("nobody on starts the clock", state["empty_since"] == now and not off)
state, off = idle.check("minecraft", MC, now + 2 * 86400, 3 * 86400, 0, {"empty_since": now})
check("minecraft stays on after 2 empty days", not off)
state, off = idle.check("minecraft", MC, now + 3 * 86400, 4 * 86400, 0, {"empty_since": now})
check("minecraft goes off after 3 empty days", off and state["empty_since"] is None)
state, off = idle.check("satisfactory", SF, now + 31 * 60, 3600, 0, {"empty_since": now})
check("satisfactory goes off after 30 empty minutes", off)
state, off = idle.check("minecraft", MC, now + 4 * 86400, 1000, 0, {"empty_since": now})
check("not right after it was turned on", not off)
state, off = idle.check("minecraft", MC, now + 4 * 86400, 5 * 86400, None, {"empty_since": now})
check("can't tell how many: never off, and the clock stops", not off and state["empty_since"] is None)
state, off = idle.check("minecraft", MC, now + 4 * 86400, 5 * 86400, 2, {"empty_since": now})
check("someone on resets it", not off and state["players"] == 2 and state["empty_since"] is None)
state, off = idle.check("minecraft", MC, now, None, None, {"empty_since": now})
check("off stays off", not off and state["players"] is None)


# ---- the Minecraft server list ping, against a fake server ----
def fake_minecraft(online, reply=None):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(5)
            size = idle.read_varint(conn)
            packet = b""
            while len(packet) < size:
                packet += conn.recv(size - len(packet))
            conn.recv(2)  # the status request
            body = (reply if reply is not None else
                    json.dumps({"version": {"name": "Paper 1.21"}, "players": {"max": 10, "online": online}})).encode()
            data = idle.varint(0) + idle.varint(len(body)) + body
            conn.sendall(idle.varint(len(data)) + data)
        server.close()
    threading.Thread(target=serve, daemon=True).start()
    return server.getsockname()[1]


check("reads how many are on", idle.minecraft_players("127.0.0.1", fake_minecraft(3)) == 3)
check("nobody on is 0, not unknown", idle.minecraft_players("127.0.0.1", fake_minecraft(0)) == 0)
check("a garbled answer is unknown", idle.minecraft_players("127.0.0.1", fake_minecraft(0, reply="not json")) is None)
spare = socket.socket(); spare.bind(("127.0.0.1", 0)); port = spare.getsockname()[1]; spare.close()
check("a server that's off is unknown", idle.minecraft_players("127.0.0.1", port, timeout=2) is None)
check("varints round-trip", all(idle.varint(n) == bytes(b) for n, b in ((0, [0]), (300, [0xAC, 0x02]), (25565, [0xDD, 0xC7, 0x01]))))


# ---- the home page switch ----
temp = Path(tempfile.mkdtemp())
for game in ("satisfactory", "minecraft"):
    (temp / "requests" / game).mkdir(parents=True)
(temp / "status").mkdir()
(temp / "status" / "status.json").write_text(json.dumps({"time": time.time(), "satisfactory": {"value": "on", "players": 1},
                                                         "minecraft": {"value": "off", "players": None}}))
os.environ["SWITCH_ORIGINS"] = "http://hq"
switch = load("switch", HERE / "switch.py")
switch.STATUS, switch.REQUESTS = str(temp / "status" / "status.json"), str(temp / "requests")
server = ThreadingHTTPServer(("127.0.0.1", 0), switch.Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"


def ask(path, body=None, headers=None):
    request = urllib.request.Request(base + path, body.encode() if body is not None else None, headers or {},
                                     method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


code, got = ask("/minecraft")
check("minecraft's state", code == 200 and got == {"state": "off", "players": None, "pending": None})
code, got = ask("/satisfactory")
check("satisfactory's state", code == 200 and got["state"] == "on" and got["players"] == 1)
check("an unknown game is 404", ask("/factorio")[0] == 404)
right = {"X-HQ-Switch": "1", "Origin": "http://hq"}
check("no header, no press", ask("/minecraft", "on", {"Origin": "http://hq"})[0] == 403)
check("another website can't press", ask("/minecraft", "on", {"X-HQ-Switch": "1", "Origin": "http://evil.example"})[0] == 403)
check("only on or off", ask("/minecraft", "reboot", right)[0] == 400)
code, got = ask("/minecraft", "on", right)
check("a press drops one word in that game's folder", code == 200 and got["pending"] == "on"
      and (temp / "requests/minecraft/want").read_text() == "on" and not (temp / "requests/satisfactory/want").exists())
check("and shows as pending", ask("/minecraft")[1]["pending"] == "on")
server.shutdown()


# ---- the root switch, with fake docker and systemctl ----
root = temp / "root"
fakebin = root / "bin"
fakebin.mkdir(parents=True)
log = root / "calls"
for tool in ("docker", "systemctl"):
    (fakebin / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> {log}\n')
    (fakebin / tool).chmod(0o755)
script = (HERE / "hq-game-switch").read_text()
script = script.replace("/opt/hq/", f"{root}/opt/").replace("/srv/hq/shared/", f"{root}/shared/") \
               .replace("/var/lib/hq-status/", f"{root}/status/")
(root / "switch").write_text(script)
for d in ("opt/minecraft", "opt/satisfactory", "status", "shared/minecraft", "shared/minecraft-chat",
          "shared/satisfactory", "shared/satisfactory-chat"):
    (root / d).mkdir(parents=True, exist_ok=True)
(root / "opt/minecraft/compose.yaml").write_text("")
(root / "opt/satisfactory/compose.yaml").write_text("")
env = {"PATH": f"{fakebin}:/usr/bin:/bin"}


def run():
    log.write_text("")
    subprocess.run(["bash", str(root / "switch")], env=env, capture_output=True, text=True, timeout=30)
    return log.read_text()


(root / "shared/minecraft-chat/want").write_text("on")
calls = run()
check("the assistant's word turns minecraft on", f"docker compose -f {root}/opt/minecraft/compose.yaml up -d" in calls
      and "satisfactory" not in calls and not (root / "shared/minecraft-chat/want").exists())
(root / "shared/satisfactory/want").write_text("off")
calls = run()
check("the button's word turns satisfactory off", f"{root}/opt/satisfactory/compose.yaml stop" in calls and "minecraft" not in calls)
(root / "shared/minecraft/want").write_text("rm -rf /")
check("anything else is thrown away", "compose" not in run() and not (root / "shared/minecraft/want").exists())
(root / "elsewhere").write_text("on")
(root / "shared/minecraft/want").symlink_to(root / "elsewhere")
check("a planted link is thrown away", "compose" not in run() and (root / "elsewhere").exists()
      and not (root / "shared/minecraft/want").is_symlink())
check("no 'doing' left behind", not list((root / "status").glob("*-doing")))

print("games", "FAILED" if failed else "ok")
sys.exit(1 if failed else 0)
