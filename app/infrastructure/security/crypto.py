from __future__ import annotations

import base64
import ctypes
import hashlib
import os
import struct
from pathlib import Path
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


FILE_MAGIC = b"CBENC1"
FIELD_PREFIX = "enc:v1:"
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
MAX_ENCRYPTED_FILE_BYTES = 512 * 1024 * 1024


class CryptoError(RuntimeError):
    pass


def secure_zero_bytearray(buf: bytearray) -> None:
    if not isinstance(buf, bytearray) or len(buf) == 0:
        return
    try:
        arr = (ctypes.c_char * len(buf)).from_buffer(buf)
        ctypes.memset(ctypes.addressof(arr), 0, len(buf))
    except Exception:
        for i in range(len(buf)):
            buf[i] = 0


def generate_master_key() -> bytes:
    return os.urandom(KEY_LEN)


def derive_key_scrypt(password: str, salt: bytes) -> bytearray:
    if not password or len(password) < 6:
        raise CryptoError("Passphrase must be at least 6 characters long.")
    if len(salt) != SALT_LEN:
        raise CryptoError("Invalid salt length.")
    pw_buf = bytearray(password.encode("utf-8"))
    try:
        derived = hashlib.scrypt(
            bytes(pw_buf),
            salt=salt,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            maxmem=64 * 1024 * 1024,
            dklen=KEY_LEN,
        )
        return bytearray(derived)
    finally:
        secure_zero_bytearray(pw_buf)


def encrypt_bytes_with_key(plaintext: bytes, key: bytes, aad: bytes = b"") -> bytes:
    if len(key) != KEY_LEN:
        raise CryptoError("AES-256-GCM requires a 32-byte key.")
    nonce = os.urandom(NONCE_LEN)
    aes = AESGCM(key)
    ct = aes.encrypt(nonce, plaintext, aad)
    return nonce + ct


def decrypt_bytes_with_key(blob: bytes, key: bytes, aad: bytes = b"") -> bytes:
    if len(key) != KEY_LEN:
        raise CryptoError("AES-256-GCM requires a 32-byte key.")
    if len(blob) < NONCE_LEN + 16:
        raise CryptoError("Encrypted payload is truncated or malformed.")
    nonce = blob[:NONCE_LEN]
    ct = blob[NONCE_LEN:]
    aes = AESGCM(key)
    try:
        return aes.decrypt(nonce, ct, aad)
    except InvalidTag as exc:
        raise CryptoError("Authentication failed: invalid key or tampered data.") from exc


def encrypt_file_with_password(
    src_path: Path,
    dst_path: Path,
    password: str,
    aad_label: str = "candybench-file-v1",
) -> Path:
    src = Path(src_path)
    dst = Path(dst_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source file not found: {src}")
    size = src.stat().st_size
    if size > MAX_ENCRYPTED_FILE_BYTES:
        raise CryptoError(f"File exceeds maximum encrypted archive limit ({MAX_ENCRYPTED_FILE_BYTES} bytes).")

    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    aad = aad_label.encode("utf-8")
    header = FILE_MAGIC + salt + nonce + struct.pack(">H", len(aad)) + aad

    key_buf = derive_key_scrypt(password, salt)
    plain_buf = bytearray()
    try:
        raw_bytes = src.read_bytes()
        plain_buf = bytearray(raw_bytes)
        aes = AESGCM(bytes(key_buf))
        ciphertext = aes.encrypt(nonce, bytes(plain_buf), header)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
        try:
            with open(tmp_dst, "wb") as fh:
                fh.write(header)
                fh.write(ciphertext)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_dst, dst)
        except Exception:
            if tmp_dst.exists():
                tmp_dst.unlink(missing_ok=True)
            raise
        return dst
    finally:
        secure_zero_bytearray(key_buf)
        secure_zero_bytearray(plain_buf)


def decrypt_file_with_password(src_path: Path, dst_path: Path, password: str) -> Path:
    src = Path(src_path)
    dst = Path(dst_path)
    if not src.is_file():
        raise FileNotFoundError(f"Encrypted file not found: {src}")
    size = src.stat().st_size
    if size > MAX_ENCRYPTED_FILE_BYTES + 4096:
        raise CryptoError("Encrypted file exceeds maximum allowed buffer size.")

    raw = src.read_bytes()
    min_header = len(FILE_MAGIC) + SALT_LEN + NONCE_LEN + 2
    if len(raw) < min_header + 16:
        raise CryptoError("Encrypted file is truncated or corrupt.")
    if raw[:len(FILE_MAGIC)] != FILE_MAGIC:
        raise CryptoError("Unrecognized encrypted file header.")

    pos = len(FILE_MAGIC)
    salt = raw[pos:pos + SALT_LEN]
    pos += SALT_LEN
    nonce = raw[pos:pos + NONCE_LEN]
    pos += NONCE_LEN
    aad_len = struct.unpack(">H", raw[pos:pos + 2])[0]
    pos += 2
    if aad_len > 1024 or pos + aad_len + 16 > len(raw):
        raise CryptoError("Malformed encrypted file header.")
    header_end = pos + aad_len
    header = raw[:header_end]
    ciphertext = raw[header_end:]

    key_buf = derive_key_scrypt(password, salt)
    plain_buf = bytearray()
    try:
        aes = AESGCM(bytes(key_buf))
        try:
            plaintext = aes.decrypt(nonce, ciphertext, header)
        except InvalidTag as exc:
            raise CryptoError("Decryption failed: wrong passphrase or tampered file.") from exc
        plain_buf = bytearray(plaintext)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
        try:
            with open(tmp_dst, "wb") as fh:
                fh.write(plain_buf)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_dst, dst)
        except Exception:
            if tmp_dst.exists():
                tmp_dst.unlink(missing_ok=True)
            raise
        return dst
    finally:
        secure_zero_bytearray(key_buf)
        secure_zero_bytearray(plain_buf)


class WorkspaceCipher:
    def __init__(self, key_bytes: Optional[bytes], enabled: bool = True) -> None:
        self._enabled = bool(enabled and key_bytes is not None)
        if key_bytes is not None:
            if len(key_bytes) != KEY_LEN:
                raise CryptoError("Workspace encryption key must be 32 bytes.")
            self._key_buf = bytearray(key_bytes)
        else:
            self._key_buf = bytearray()

    @property
    def enabled(self) -> bool:
        return self._enabled and len(self._key_buf) == KEY_LEN

    def encrypt_text(self, text: str, context: str = "") -> str:
        if not self.enabled or not text:
            return text
        if text.startswith(FIELD_PREFIX):
            return text
        blob = encrypt_bytes_with_key(text.encode("utf-8"), bytes(self._key_buf), aad=context.encode("utf-8"))
        return FIELD_PREFIX + base64.b64encode(blob).decode("ascii")

    def decrypt_text(self, value: str, context: str = "") -> str:
        if not value or not value.startswith(FIELD_PREFIX):
            return value
        if len(self._key_buf) != KEY_LEN:
            raise CryptoError("Encrypted workspace field cannot be decrypted without workspace key.")
        encoded = value[len(FIELD_PREFIX):]
        try:
            blob = base64.b64decode(encoded.encode("ascii"))
        except Exception as exc:
            raise CryptoError("Corrupted encrypted field encoding.") from exc
        plain = decrypt_bytes_with_key(blob, bytes(self._key_buf), aad=context.encode("utf-8"))
        return plain.decode("utf-8")

    def close(self) -> None:
        secure_zero_bytearray(self._key_buf)
        self._enabled = False
