"""Makes the assistant's and Aiden's Matrix accounts. Run once by install.sh, as root.

Aiden types their own password. It's never shown, logged or stored by this script.
"""
import getpass
import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

REGISTER = "http://127.0.0.1:8008/_synapse/admin/v1/register"


def register(name, shown, password, secret):
    """True if made, False if it already exists."""
    with urllib.request.urlopen(REGISTER, timeout=15) as response:
        nonce = json.load(response)["nonce"]
    message = "\0".join((nonce, name, password, "notadmin")).encode()
    body = {"nonce": nonce, "username": name, "displayname": shown, "password": password, "admin": False,
            "inhibit_login": True, "mac": hmac.new(secret.encode(), message, hashlib.sha1).hexdigest()}
    try:
        urllib.request.urlopen(urllib.request.Request(
            REGISTER, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=30).close()
        return True
    except urllib.error.HTTPError as error:
        code = json.load(error).get("errcode")
        if code == "M_USER_IN_USE":
            return False
        sys.exit(f"couldn't make {name}: {code}")


def choose():
    print("Pick a password for your chat account (user: aiden). 12+ characters.")
    print("Save it in your password manager. Don't paste it to Claude.")
    while True:
        first = getpass.getpass("password: ")
        if len(first) < 12:
            print("too short")
        elif len(first.encode()) > 512:
            print("too long")
        elif first != getpass.getpass("again: "):
            print("those didn't match")
        else:
            return first


def main():
    secrets = Path("/etc/hq-chat")
    secret = (secrets / "matrix/registration").read_text().strip()
    user, name = sys.argv[1], sys.argv[2]  # her account and display name, from face/identity.json
    register(user, name, (secrets / f"{user}/{user}_password").read_text().strip(), secret)
    print("account made" if register("aiden", "Aiden", choose(), secret) else "aiden already existed, password unchanged")


if __name__ == "__main__":
    main()
