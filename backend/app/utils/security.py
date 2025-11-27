from __future__ import annotations

import base64
import hashlib
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jose import jwt
from passlib.context import CryptContext

from app.config import get_settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "HS256"


def _settings():
    return get_settings()


def get_password_hash(password: str) -> str:
    # Truncate password to 72 bytes for bcrypt compatibility
    password_bytes = password.encode('utf-8')
    if len(password_bytes) > 72:
        password = password[:72]
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    # Truncate password to 72 bytes for bcrypt compatibility
    password_bytes = plain_password.encode('utf-8')
    if len(password_bytes) > 72:
        plain_password = plain_password[:72]
    return pwd_context.verify(plain_password, hashed_password)


def _default_expiry() -> timedelta:
    settings = _settings()
    return timedelta(hours=settings.JWT_EXPIRATION_HOURS)


def create_access_token(subject: str, expires_delta: timedelta | None = None, **extra: Any) -> str:
    settings = _settings()
    expire = datetime.now(timezone.utc) + (expires_delta or _default_expiry())
    to_encode = {"exp": expire, "sub": str(subject), **extra}
    return jwt.encode(to_encode, settings.JWT_SECRET, algorithm=ALGORITHM)


def token_expiry_seconds() -> int:
    return int(_default_expiry().total_seconds())


def _encryption_key() -> bytes:
    settings = _settings()
    return hashlib.sha256(settings.JWT_SECRET.encode("utf-8")).digest()


def encrypt_token(value: str) -> tuple[bytes, bytes]:
    aesgcm = AESGCM(_encryption_key())
    iv = os.urandom(12)
    ciphertext = aesgcm.encrypt(iv, value.encode("utf-8"), None)
    return ciphertext, iv


def decrypt_token(ciphertext: bytes, iv: bytes) -> str:
    aesgcm = AESGCM(_encryption_key())
    plaintext = aesgcm.decrypt(iv, ciphertext, None)
    return plaintext.decode("utf-8")


def encode_bytes(value: bytes) -> str:
    return base64.b64encode(value).decode("utf-8")


def decode_bytes(value: str) -> bytes:
    return base64.b64decode(value.encode("utf-8"))

