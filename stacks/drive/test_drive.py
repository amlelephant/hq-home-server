"""The hq drive's places: reading places.conf and making mount units, on temp folders with a fake systemctl.

    cd stacks/drive && python3 test_drive.py
"""
import sys; sys.dont_write_bytecode = True  # noqa: E702
import importlib.machinery
import importlib.util
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
failed = []


def check(name, ok):
    print("ok  " if ok else "FAIL", name)
    if not ok:
        failed.append(name)


loader = importlib.machinery.SourceFileLoader("places", str(HERE / "hq-drive-places"))
spec = importlib.util.spec_from_loader("places", loader)
places = importlib.util.module_from_spec(spec)
loader.exec_module(places)


def refused(text):
    try:
        places.parse(text)
        return False
    except ValueError:
        return True


# reading the list
example = (HERE / "places.example.conf").read_text()
check("the example is one place on the hard drive", places.parse(example) == [("hq", "/srv/media/drive", "local")])
check("a NAS line reads", places.parse("hq /srv/media/drive local\nnas nas.local:/volume1/drive nfs  # the NAS\n")[1]
      == ("nas", "nas.local:/volume1/drive", "nfs"))
check("an smb NAS line reads", places.parse("box //nas.local/drive smb")[0][2] == "smb")
check("no places is refused", refused("# nothing\n"))
check("a name twice is refused", refused("hq /a local\nhq /b local"))
check("odd names are refused", refused("Big-Disk /a local") and refused("1st /a local"))
check("system folders can't be shared", all(refused(f"x {p} local") for p in ("/etc", "/proc/1", "/", "/srv/drive", "/srv/drive/hq", "/srv/../etc")))
check("relative paths can't be shared", refused("x srv/media local"))
check("an unknown kind is refused", refused("x /srv/media ftp"))
check("a bad nfs address is refused", refused("x nas.local/drive nfs") and refused("x nas;rm:/x nfs"))
check("a bad smb address is refused", refused("x nas.local/drive smb") and refused("x //nas/../x smb"))
check("missing parts are refused", refused("hq /srv/media/drive"))

# the units
file, text = places.unit("hq", "/srv/media/drive", "local")
check("a local place is a bind mount at /srv/drive/hq", file == "srv-drive-hq.mount" and "What=/srv/media/drive" in text
      and "Where=/srv/drive/hq" in text and "Options=bind" in text and text.startswith(places.MARK))
file, text = places.unit("nas", "nas.local:/volume1/drive", "nfs")
check("an nfs NAS won't stop hq booting if it's off", "Type=nfs" in text and "nofail" in text and "_netdev" in text
      and "remote-fs.target" in text)
file, text = places.unit("box", "//nas.local/drive", "smb")
check("an smb NAS logs in from a root-only file, files owned by aiden", "Type=cifs" in text
      and "credentials=/etc/hq-drive/box.login" in text and "uid=1000" in text and "password" not in text)

# running it: adds, keeps and removes units, never touches files in a place
temp = Path(tempfile.mkdtemp())
bin_ = temp / "bin"
bin_.mkdir()
calls = temp / "calls"
(bin_ / "systemctl").write_text(f'#!/bin/sh\necho "$*" >> {calls}\n[ "$1" = is-active ] && echo active\nexit 0\n')
(bin_ / "systemctl").chmod(0o755)
(temp / "units").mkdir()
(temp / "disk").mkdir()
(temp / "disk2").mkdir()
places.UNITS, places.ROOT, places.PLACES = temp / "units", temp / "drive", temp / "places.conf"
import os  # noqa: E402
os.environ["PATH"] = f"{bin_}:{os.environ['PATH']}"
(temp / "units" / "srv-drive-other.mount").write_text("[Unit]\nnot ours\n")


def run(conf):
    places.PLACES.write_text(conf)
    calls.write_text("")
    try:
        places.main()
        code = 0
    except SystemExit as e:
        code = e.code
    return code, calls.read_text()


code, said = run(f"hq {temp}/disk local\nold {temp}/disk2 local\n")
check("first run makes both units and starts them", code == 0 and (temp / "units/srv-drive-hq.mount").exists()
      and (temp / "units/srv-drive-old.mount").exists() and "restart srv-drive-hq.mount" in said
      and (temp / "drive/hq").is_dir())
code, said = run(f"hq {temp}/disk local\nold {temp}/disk2 local\n")
check("an unchanged place isn't remounted", "restart" not in said and "start srv-drive-hq.mount" in said)
(temp / "disk2" / "keep.txt").write_text("mine")
code, said = run(f"hq {temp}/disk local\n")
check("a place taken off is unmounted, its files kept", "disable --now srv-drive-old.mount" in said
      and not (temp / "units/srv-drive-old.mount").exists() and (temp / "disk2/keep.txt").read_text() == "mine")
check("units it didn't make are left alone", (temp / "units/srv-drive-other.mount").exists())
code, _ = run(f"hq {temp}/missing local\n")
check("a folder that isn't there stops it", code not in (0, None))
code, _ = run("box //nas.local/drive smb\n")
check("an smb place without its login file stops it", code not in (0, None))

print("drive", "FAILED" if failed else "ok")
sys.exit(1 if failed else 0)
