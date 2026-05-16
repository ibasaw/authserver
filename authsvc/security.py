from __future__ import annotations

from passlib.context import CryptContext


# Maximum accepted plaintext password length, in bytes (UTF-8 encoded).
# argon2 will happily hash multi-megabyte inputs; without a cap, an attacker
# can DoS /register or /login by submitting huge passwords. 1024 bytes is far
# above any realistic human-chosen password and well below abuse territory.
MAX_PASSWORD_BYTES: int = 1024

# argon2id only. The previous "bcrypt verify fallback" was a leftover from the
# Mongo migration — there are no bcrypt-hashed rows in Postgres, and the
# bcrypt backend is no longer installed (see requirements.txt), so keeping
# "bcrypt" in `schemes` would only mask MissingBackendError exceptions inside
# verify_password.
#
# Parameters are pinned explicitly (passlib's defaults pick parallelism=8,
# which trades memory-hardness for parallel speed). Values follow OWASP 2023
# guidance for argon2id: memory >= 19 MiB, time >= 2, parallelism = 1.
_pwd_context = CryptContext(
    schemes=["argon2"],
    deprecated="auto",
    argon2__memory_cost=65536,  # 64 MiB per hash
    argon2__time_cost=3,
    argon2__parallelism=1,
)


def hash_password(plain: str) -> str:
    if len(plain.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"password exceeds maximum length of {MAX_PASSWORD_BYTES} bytes"
        )
    return _pwd_context.hash(plain)


def verify_password(plain: str, stored_hash: str) -> bool:
    if len(plain.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return False
    try:
        return _pwd_context.verify(plain, stored_hash)
    except Exception:
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _pwd_context.needs_update(stored_hash)


# Pre-computed argon2id hash of a fixed dummy password. Used by the login path
# when the username does not exist, so that a "user not found" response takes
# roughly the same time as a "wrong password" response — closes the
# username-enumeration timing side-channel. The hash itself is never compared
# against a real user; we only need passlib to spend CPU on a verify.
_DUMMY_HASH: str = _pwd_context.hash("not-a-real-password")


def dummy_verify() -> None:
    """Burn argon2 CPU equivalent to a real verify(). Result is intentionally
    discarded. Call from the "user not found" branch of login."""
    try:
        _pwd_context.verify("not-a-real-password", _DUMMY_HASH)
    except Exception:
        pass
