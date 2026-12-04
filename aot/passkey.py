"""The ways a person can say yes: a finger that stays on the button, Face ID or Touch ID, an authenticator app,
or the code of the terminal. The person picks one on the page.

Face ID or Touch ID, the strongest:

The private key never leaves the person's device: an agent can read this file, it cannot sign. Each signature is asked
for one decision and one answer, and works once.

Needs a secure address (AOT_ORIGIN=https://...). Without it, or without a known device, the page asks for the code.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from base64 import b32decode, b32encode, urlsafe_b64decode, urlsafe_b64encode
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
        """From a page the person opened with the address of their terminal."""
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


class Authenticator:
    """Google Authenticator and the like: a new code every 30 seconds (RFC 6238), each one used once."""

    def __init__(self, path: Path = Path(os.environ.get("AOT_AUTHENTICATOR", Path.home() / ".config" / "aot" / "authenticator.json"))):
        self.path, self._new, self._last, self._wrong, self._lock = path, "", 0, 0, threading.Lock()

    def secret(self) -> str:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))["secret"]
        except (OSError, ValueError, KeyError):
            return ""

    def start(self) -> dict:
        """What the person scans, once. It counts only after a first right code."""
        import segno

        self._new = self._new or b32encode(secrets.token_bytes(20)).decode()
        uri = f"otpauth://totp/Ronron?secret={self._new}&issuer=Ahead%20of%20Time"
        return {"uri": uri, "rows": ["".join(str(int(x)) for x in row) for row in segno.make(uri, error="m").matrix]}

    @staticmethod
    def at(secret: str, step: int) -> str:
        h = hmac.new(b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
        i = h[-1] & 15
        return f"{(int.from_bytes(h[i : i + 4], 'big') & 0x7FFFFFFF) % 10**6:06d}"

    def check(self, typed: str, now: float | None = None) -> bool:
        step = int((time.time() if now is None else now) // 30)
        with self._lock:
            known = self.secret()
            secret = known or self._new
            if not secret or self._wrong >= 5:
                return False
            for s in (step - 1, step, step + 1):
                if s > self._last and hmac.compare_digest(self.at(secret, s), "".join(c for c in str(typed) if c.isdigit())):
                    self._last, self._wrong = s, 0
                    if not known:
                        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        self.path.touch(mode=0o600)
                        self.path.write_text(json.dumps({"secret": secret}), encoding="utf-8")
                    return True
            self._wrong += 1
            return False


class Holds:
    """A finger that stays on the button: the time is measured here, not on the page."""

    LEAST = 1.8  # seconds

    def __init__(self):
        self._since: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def start(self, action_id: str) -> str:
        t = secrets.token_urlsafe(16)
        with self._lock:
            now = time.monotonic()
            self._since = {k: v for k, v in self._since.items() if now - v[0] < 60} | {t: (now, action_id)}
        return t

    def done(self, token: str, action_id: str) -> bool:
        with self._lock:
            since, asked = self._since.pop(str(token), (float("inf"), ""))
        return asked == action_id and time.monotonic() - since >= self.LEAST
