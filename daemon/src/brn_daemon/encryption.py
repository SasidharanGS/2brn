"""Screenshot encryption.

Design
------
- AES-256-GCM (authenticated encryption — both confidentiality and tamper detection).
- PBKDF2-HMAC-SHA256, 600,000 iterations (OWASP recommendation as of 2023) for password-based
  key derivation. Argon2id would be stronger but PBKDF2 is built into the `cryptography` library
  we already depend on, and 600k iterations on SHA256 is acceptable for a desktop-app threat model.
- Per-file random 12-byte nonce. Standard for AES-GCM.
- 16-byte random salt, generated once and stored in `~/.2brn/encryption.json`. The salt is not
  secret — its only job is to make rainbow tables useless.
- Password verifier: a known plaintext encrypted with the derived key, stored in encryption.json.
  On startup, the daemon attempts to decrypt the verifier. If the GCM tag check fails the password
  is wrong; otherwise the derived key is correct.
- Envelope encryption (state version 2): screenshots are encrypted with a random *data key*, and
  encryption.json stores that key wrapped (encrypted) with the password-derived key. Changing the
  password re-wraps the data key and never touches a screenshot, so it can't leave files under a
  key that's gone. Version 1 state has no wrapped key: there the password-derived key is the data
  key, and the first password change turns it into a wrapped one (still no file is rewritten).

File format
-----------
Encrypted screenshots: ``[12-byte nonce][ciphertext][16-byte GCM tag]``
(``AESGCM.encrypt`` returns ``ciphertext || tag`` already concatenated, so we just prepend
the nonce.)

File extension convention
-------------------------
- Plain JPEG: ``<timestamp>.jpg``
- Encrypted JPEG: ``<timestamp>.jpg.enc``

Threat model
------------
- Attacker who copies the screenshots folder (cloud sync, backup leak, malware exfiltration)
  cannot view the captured images without the password.
- The user's OS account is trusted — the password is stored in the OS keychain (accessible to
  the user's daemon process when the keychain is unlocked).
"""
from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from brn_daemon.db import get_brn_home

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

KDF_ITERATIONS = 600_000
KEY_LENGTH = 32          # AES-256
NONCE_LENGTH = 12        # GCM standard
SALT_LENGTH = 16
GCM_TAG_LENGTH = 16
VERIFIER_PLAINTEXT = b"2brn-screenshot-verifier-v1"
ENCRYPTED_EXT = ".jpg.enc"


# ── State persisted on disk ──────────────────────────────────────────────────

@dataclass
class EncryptionState:
    salt: bytes
    verifier: bytes      # nonce(12) + ciphertext + tag(16) of VERIFIER_PLAINTEXT
    version: int = 1
    wrapped_key: bytes | None = None  # the data key, encrypted with the password key (version 2)


def _state_path() -> Path:
    return get_brn_home() / "encryption.json"


def load_encryption_state() -> EncryptionState | None:
    path = _state_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        wrapped = data.get("wrapped_key")
        return EncryptionState(
            salt=base64.b64decode(data["salt"]),
            verifier=base64.b64decode(data["verifier"]),
            version=data.get("version", 1),
            wrapped_key=base64.b64decode(wrapped) if wrapped else None,
        )
    except (json.JSONDecodeError, KeyError, ValueError):
        logger.exception("Corrupt encryption.json — encryption disabled")
        return None


def save_encryption_state(state: EncryptionState) -> None:
    """Write encryption.json atomically: a crash mid-write never leaves a half-written key."""
    get_brn_home().mkdir(parents=True, exist_ok=True)
    data: dict[str, object] = {
        "version": state.version,
        "salt": base64.b64encode(state.salt).decode("ascii"),
        "verifier": base64.b64encode(state.verifier).decode("ascii"),
    }
    if state.wrapped_key is not None:
        data["wrapped_key"] = base64.b64encode(state.wrapped_key).decode("ascii")
    tmp = _state_path().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, _state_path())


def delete_encryption_state() -> None:
    path = _state_path()
    if path.exists():
        path.unlink()


# ── Key derivation & primitives ──────────────────────────────────────────────

def derive_key(password: str, salt: bytes) -> bytes:
    """Derive a 32-byte AES key from the password using PBKDF2-HMAC-SHA256."""
    if not password:
        raise ValueError("password must not be empty")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_LENGTH,
        salt=salt,
        iterations=KDF_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_bytes(plaintext: bytes, key: bytes) -> bytes:
    """Return ``nonce || ciphertext || tag``."""
    nonce = os.urandom(NONCE_LENGTH)
    aesgcm = AESGCM(key)
    ct = aesgcm.encrypt(nonce, plaintext, associated_data=None)
    return nonce + ct


def decrypt_bytes(blob: bytes, key: bytes) -> bytes:
    """Reverse of :func:`encrypt_bytes`. Raises on tamper / wrong key."""
    if len(blob) < NONCE_LENGTH + GCM_TAG_LENGTH:
        raise ValueError("ciphertext too short")
    nonce, ct = blob[:NONCE_LENGTH], blob[NONCE_LENGTH:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ct, associated_data=None)


# ── High-level password lifecycle ────────────────────────────────────────────

def _wrap(data_key: bytes, password: str) -> EncryptionState:
    """Version-2 state protecting ``data_key`` with ``password``."""
    salt = os.urandom(SALT_LENGTH)
    password_key = derive_key(password, salt)
    return EncryptionState(
        salt=salt,
        verifier=encrypt_bytes(VERIFIER_PLAINTEXT, password_key),
        version=2,
        wrapped_key=encrypt_bytes(data_key, password_key),
    )


def initialize_encryption(password: str) -> bytes:
    """Set up encryption for the first time.

    Generates a random data key, persists it wrapped with the password to
    ``encryption.json``, and returns the data key for the caller to cache in memory.
    Raises ``RuntimeError`` if encryption is already initialised.
    """
    if load_encryption_state() is not None:
        raise RuntimeError("encryption already initialised; use change_password or disable first")
    data_key = os.urandom(KEY_LENGTH)
    save_encryption_state(_wrap(data_key, password))
    return data_key


def change_password(state: EncryptionState, old_password: str, new_password: str) -> EncryptionState | None:
    """The state that protects the same data key with ``new_password`` instead (not yet
    saved), or ``None`` if ``old_password`` is wrong. Screenshots stay as they are."""
    data_key = verify_password(old_password, state)
    if data_key is None:
        return None
    return _wrap(data_key, new_password)


def verify_password(password: str, state: EncryptionState | None = None) -> bytes | None:
    """Check the password against the stored verifier and return the data key.

    Returns ``None`` if the password is wrong or encryption isn't set up.
    """
    if state is None:
        state = load_encryption_state()
    if state is None:
        return None
    try:
        password_key = derive_key(password, state.salt)
        pt = decrypt_bytes(state.verifier, password_key)
        if pt != VERIFIER_PLAINTEXT:
            return None
        if state.wrapped_key is None:
            return password_key  # version 1: the password key is the data key
        return decrypt_bytes(state.wrapped_key, password_key)
    except Exception:
        # Keep broad: can be OSError (missing file), json.JSONDecodeError, or
        # unexpected crypto errors — all mean "no valid metadata, disable encryption"
        return None


def is_initialised() -> bool:
    return load_encryption_state() is not None


def is_locked(key: bytes | None) -> bool:
    """Encryption is on but its key isn't loaded (no or wrong password in the keychain).
    Capture stops until the password is entered: it never falls back to plaintext."""
    return key is None and is_initialised()


# ── Bulk file operations ─────────────────────────────────────────────────────

def _iter_screenshots(suffix: str) -> list[Path]:
    root = get_brn_home() / "screenshots"
    if not root.exists():
        return []
    return [p for p in root.rglob("*") if p.is_file() and str(p).endswith(suffix)]


def encrypt_existing_screenshots(key: bytes) -> tuple[int, int]:
    """Encrypt every plaintext ``.jpg`` under ``~/.2brn/screenshots/``.

    Returns (success_count, failure_count). On success, the plaintext file is deleted and a
    new ``.jpg.enc`` sibling is created. The DB rows still point at the old ``.jpg`` path —
    callers must update the DB separately.
    """
    success = failed = 0
    for jpg in _iter_screenshots(".jpg"):
        if jpg.name.endswith(ENCRYPTED_EXT):
            continue
        enc = jpg.with_suffix(".jpg" + ENCRYPTED_EXT[4:])  # → .jpg.enc
        try:
            blob = encrypt_bytes(jpg.read_bytes(), key)
            enc.write_bytes(blob)
            jpg.unlink()
            success += 1
        except (OSError, ValueError, InvalidTag):
            logger.exception("Could not encrypt %s", jpg)
            if enc.exists():
                enc.unlink()  # don't leave a half-written file
            failed += 1
    return success, failed


def decrypt_all_screenshots(key: bytes) -> tuple[int, int]:
    """Decrypt every ``.jpg.enc`` back to plaintext ``.jpg`` (delete the ``.enc``)."""
    success = failed = 0
    for enc in _iter_screenshots(ENCRYPTED_EXT):
        jpg = enc.with_suffix("")  # strips ".enc" → .jpg
        try:
            pt = decrypt_bytes(enc.read_bytes(), key)
            jpg.write_bytes(pt)
            enc.unlink()
            success += 1
        except (OSError, ValueError, InvalidTag):
            # InvalidTag: wrong key or a damaged file. Leave it as it is.
            logger.exception("Could not decrypt %s", enc)
            failed += 1
    return success, failed

