"""Encryption of PHI fields, token hashing and the tamper-evident audit chain."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets

from cryptography.fernet import Fernet


class Crypto:
    """Field-level encryption for PHI (names, dates of birth, phone numbers, results)."""

    def __init__(self, key: str | bytes):
        self.f = Fernet(key)

    @staticmethod
    def new_key() -> str:
        return Fernet.generate_key().decode()

    def enc(self, value) -> str | None:
        if value is None:
            return None
        return self.f.encrypt(json.dumps(value).encode()).decode()

    def dec(self, token: str | None):
        if token is None:
            return None
        return json.loads(self.f.decrypt(token.encode()))


def new_token() -> str:
    return secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


GENESIS = "0" * 64


def chain_hash(prev_hash: str, entry: dict) -> str:
    body = json.dumps(entry, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def pseudonym(patient_id: int, salt: str) -> str:
    """Stable research ID that can't be reversed without the salt."""
    return hmac.new(salt.encode(), str(patient_id).encode(), hashlib.sha256).hexdigest()[:16]
