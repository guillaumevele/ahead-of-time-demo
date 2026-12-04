"""The yes of a person, by Face ID or Touch ID, instead of the code of the terminal.

The private key never leaves the person's device: an agent can read this file, it cannot sign. Each signature is asked
for one decision and one answer, and works once. A device is added only with the code shown in the terminal.

Needs a secure address (AOT_ORIGIN=https://...). Without it, or without a known device, the page asks for the code.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from pathlib import Path
from urllib.parse import urlsplit

from .store import ROOT

PATH = Path(os.environ.get("AOT_PASSKEYS", ROOT / ".passkeys.json"))
ALIVE = 8 * 3600  # seconds: a page can stay open the whole day; each question still works once


def b64(data: bytes) -> str:
    return urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))


class Passkeys:
    def __init__(self, origin: str = "", path: Path = PATH):
        self.origin, self.path = origin.rstrip("/"), path
        self.rp = urlsplit(self.origin).hostname or ""
        self._asked: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def known(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def ask(self, purpose: str) -> dict:
        """A challenge for one purpose ("approve <id>", "reject <id>" or "add"), used once."""
        c = b64(secrets.token_bytes(32))
        with self._lock:
            now = time.monotonic()
            self._asked = {k: v for k, v in self._asked.items() if v[0] > now}
            self._asked[c] = (now + ALIVE, purpose)
        return {"challenge": c, "rp": self.rp, "origin": self.origin, "ids": [k["id"] for k in self.known()]}

    def _client(self, data: bytes, kind: str, purpose: str) -> None:
        said = json.loads(data)
        with self._lock:
            until, asked = self._asked.pop(str(said.get("challenge")), (0.0, ""))
        if said.get("type") != kind or said.get("origin") != self.origin or asked != purpose or until < time.monotonic():
            raise ValueError("not the answer to this question")

    def _device(self, data: bytes) -> None:
        if data[:32] != hashlib.sha256(self.rp.encode()).digest() or data[32] & 0b101 != 0b101:
            raise ValueError("the person was not verified")  # present, and recognised (face, finger or the device's code)

    def add(self, key: dict, name: str) -> None:
        """Only after the code of the terminal was checked."""
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import load_der_public_key

        self._client(unb64(key["client"]), "webauthn.create", "add")
        self._device(unb64(key["device"]))
        if not isinstance(load_der_public_key(unb64(key["public"])), ec.EllipticCurvePublicKey):
            raise ValueError("unknown kind of key")
        keys = [k for k in self.known() if k["id"] != key["id"]] + [{"id": str(key["id"]), "public": str(key["public"]), "name": name}]
        self.path.write_text(json.dumps(keys, indent=1), encoding="utf-8")

    def check(self, key: dict, purpose: str) -> str | None:
        """The name of the person who signed this answer, or None."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import load_der_public_key

        try:
            mine = next(k for k in self.known() if k["id"] == key["id"])
            client, device = unb64(key["client"]), unb64(key["device"])
            self._client(client, "webauthn.get", purpose)
            self._device(device)
            load_der_public_key(unb64(mine["public"])).verify(
                unb64(key["signature"]), device + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
            return mine["name"]
        except (InvalidSignature, StopIteration, ValueError, KeyError, TypeError, IndexError):
            return None
