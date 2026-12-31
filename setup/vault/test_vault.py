"""Tests for hq-vault's mirroring, with made-up files and rsync between two local folders.  python3 test_vault.py"""
import importlib.machinery, importlib.util, json, os, subprocess, sys, tempfile
from datetime import date, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
tmp = Path(tempfile.mkdtemp())
(tmp / "state").mkdir()
os.environ["HQ_VAULT_CONF"] = str(tmp / "config.json")
(tmp / "config.json").write_text(json.dumps({
    "address": "100.64.0.2", "keys": str(tmp), "mount": "/", "photos": str(tmp / "photos"), "files": str(tmp / "files"),
    "repo": str(tmp / "repo"), "password": str(tmp / "pw"), "state": str(tmp / "state"), "log": str(tmp / "log"), "min_free_gb": 0}))
loader = importlib.machinery.SourceFileLoader("hq_vault", str(Path(__file__).with_name("hq-vault")))
v = importlib.util.module_from_spec(importlib.util.spec_from_loader("hq_vault", loader))
loader.exec_module(v)
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", name)


def refused(work):
    try:
        work()
    except v.Failed as e:
        return str(e)
    except subprocess.CalledProcessError as e:
        return f"rsync {e.returncode}"


# vault is two local folders here: no ssh, everything else is the real thing
vault = {"photoread": tmp / "vault-photos", "fileread": tmp / "vault-files"}
v.rsync = lambda *args, ok=(0,): v.run("/usr/bin/rsync", *args, ok=ok)
v.source = lambda path="", login="photoread": f"{vault[login]}/{path}"
for d in vault.values():
    d.mkdir()
there, here = vault["fileread"], tmp / "files" / "current"
(there / "School stuff").mkdir()
(there / "School stuff" / "notes 1.txt").write_text("one")
(there / "keep.txt").write_text("keep")

check("no marker: nothing is copied", "isn't there" in (refused(v.files) or "") and not here.exists())
(there / ".hq-files").write_text("x")
check("first copy", v.files() == {"files": 2} and (here / "School stuff" / "notes 1.txt").read_text() == "one")
check("the marker isn't copied", not (here / ".hq-files").exists())
check("only root can read the copies", (here / "keep.txt").stat().st_mode & 0o077 == 0)

(there / "School stuff" / "notes 1.txt").write_text("two, longer")
(there / "keep.txt").unlink()
kept = tmp / "files" / "removed" / date.today().isoformat()
check("a change and a deletion come over", v.files() == {"files": 1} and (here / "School stuff" / "notes 1.txt").read_text() == "two, longer")
check("the old versions are kept", (kept / "School stuff" / "notes 1.txt").read_text() == "one" and (kept / "keep.txt").read_text() == "keep")

(there / ".hq-files").unlink()
(there / "School stuff" / "notes 1.txt").unlink()
check("drive missing on vault: the copy is left alone", refused(v.files) and (here / "School stuff" / "notes 1.txt").exists())
(there / ".hq-files").write_text("x")

old = tmp / "files" / "removed" / (date.today() - timedelta(days=v.KEEP_REMOVED_DAYS + 1)).isoformat()
old.mkdir()
(tmp / "files" / "removed" / "my notes").mkdir()
v.files()
check("old versions go after 90 days, nothing else does", not old.exists() and kept.exists() and (tmp / "files" / "removed" / "my notes").exists())

for n in range(5):
    (there / f"{n}.txt").write_text("x")
v.files()
v.MOST_DELETIONS = 2
for n in range(5):
    (there / f"{n}.txt").unlink()
check("a mass deletion stops and says so", "disappeared" in (refused(v.files) or "") and len(list(here.glob("*.txt"))) == 3)

photos = vault["photoread"]
(photos / ".hq-photos").write_text("x")
for name in ("upload/a.jpg", "thumbs/a.webp", "backups/db.sql.gz"):
    (photos / name).parent.mkdir()
    (photos / name).write_text(name)
check("photos: originals and the database, not thumbnails", v.photos() == {"files": 1, "database": True}
      and (tmp / "photos" / "database" / "db.sql.gz").exists() and not (tmp / "photos" / "current" / "thumbs").exists())
check("photos and files don't mix", not (here / "upload").exists())

print(f"\n{fails} failed")
sys.exit(bool(fails))
