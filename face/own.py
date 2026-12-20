"""The assistant's own words: her name, persona, sample exchanges and first self-description stay on hq, out of the
public repo. Each has a plain .example version in git, used when the real one isn't there (a fresh clone, the tests)."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def own(name):
    """The text of face/<name>, or of its .example twin (persona.md -> persona.example.md) if the real one is absent."""
    real = HERE / name
    if real.is_file():
        return real.read_text()
    stem, dot, ext = name.rpartition(".")
    return (HERE / f"{stem}.example.{ext}").read_text()


# who she is: her name, her Matrix account, and a few lines only her story has (identity.json, kept on hq)
IDENTITY = json.loads(own("identity.json"))
NAME = IDENTITY["name"]
USER = IDENTITY.get("user") or NAME.lower()   # her Matrix account, and how her texts are marked in the archive


def named(text):
    """Prompts in the code say $NAME (and $name, lowercase) where her name goes; this fills it in."""
    return text.replace("$NAME", NAME).replace("$name", NAME.lower()) if isinstance(text, str) else text
