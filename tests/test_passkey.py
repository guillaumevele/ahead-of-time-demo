"""The yes by Face ID or Touch ID: one signature, for one decision, from a device added with the terminal's code."""

import hashlib
import json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from aot.passkey import Authenticator, Passkeys, b64

SITE = "https://tool.example"


class Device:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = b64(b"device-one")

    def client(self, kind, challenge, origin=SITE):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin}).encode()

    def data(self, flags=0b101, rp="tool.example"):
        return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + b"\0\0\0\0"

    def new(self, challenge):
        public = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return {"id": self.id, "client": b64(self.client("webauthn.create", challenge)), "device": b64(self.data()), "public": b64(public)}

    def sign(self, challenge, origin=SITE, flags=0b101):
        c, d = self.client("webauthn.get", challenge, origin), self.data(flags)
        return {"id": self.id, "client": b64(c), "device": b64(d), "signature": b64(self.key.sign(d + hashlib.sha256(c).digest(), ec.ECDSA(hashes.SHA256())))}


@pytest.fixture()
def known(tmp_path):
    keys, device = Passkeys(SITE, tmp_path / "keys.json"), Device()
    keys.add(device.new(keys.ask("add")["challenge"]), "Alice")
    return keys, device


def test_a_signature_is_worth_one_answer_once(known):
    keys, device = known
    signed = device.sign(keys.ask("approve a1")["challenge"])
    assert keys.check(signed, "approve a1") == "Alice"
    assert keys.check(signed, "approve a1") is None  # used


def test_a_signature_for_something_else_is_refused(known):
    keys, device = known
    assert keys.check(device.sign(keys.ask("approve a1")["challenge"]), "approve b2") is None
    assert keys.check(device.sign(keys.ask("reject a1")["challenge"]), "approve a1") is None
    assert keys.check(device.sign(keys.ask("approve a1")["challenge"], origin="https://evil.example"), "approve a1") is None
    assert keys.check(device.sign(keys.ask("approve a1")["challenge"], flags=0b001), "approve a1") is None  # nobody recognised
    assert keys.check(device.sign("made-up"), "approve a1") is None


def test_another_key_is_refused(known):
    keys, _ = known
    assert keys.check(Device().sign(keys.ask("approve a1")["challenge"]), "approve a1") is None
    with pytest.raises(ValueError):
        keys.add(Device().new("made-up"), "Mallory")


def test_an_authenticator_code_counts_once(tmp_path):
    app = Authenticator(tmp_path / "app.json")
    secret = app.start()["uri"].split("secret=")[1].split("&")[0]
    assert not app.check("000000" if app.at(secret, 10) != "000000" else "111111", 300)
    assert app.check(app.at(secret, 10), 300) and not app.check(app.at(secret, 10), 300)
    assert Authenticator(tmp_path / "app.json").check(app.at(secret, 11), 330)  # kept for the next start
    assert Authenticator.at("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1) == "287082"  # RFC 6238, first vector
