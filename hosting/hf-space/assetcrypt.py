"""Chunked AES-256-GCM for big weight files. Lets the weights sit in a PUBLIC Hugging Face repo as ciphertext only; the key is a private Space secret.
File format: b"SHENC1" then repeated [4-byte big-endian length][12-byte nonce][ciphertext+16-byte tag] for 64 MiB plaintext chunks."""
import hashlib, hmac, os, struct
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"SHENC1"
CHUNK = 64 * 1024 * 1024


def derive_key(secret: str, name: str) -> bytes:
    return hmac.new(secret.strip().encode(), f"asset-key:{name}".encode(), hashlib.sha256).digest()


def encrypt_file(src: str, dst: str, key: bytes, name: str) -> None:
    aes = AESGCM(key)
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(MAGIC)
        i = 0
        while True:
            block = fi.read(CHUNK)
            if not block:
                break
            nonce = os.urandom(12)
            ct = aes.encrypt(nonce, block, f"{name}|{i}".encode())
            fo.write(struct.pack(">I", len(ct)) + nonce + ct)
            i += 1


def decrypt_file(src: str, dst: str, key: bytes, name: str) -> None:
    aes = AESGCM(key)
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        if fi.read(len(MAGIC)) != MAGIC:
            raise ValueError("not an encrypted asset")
        i = 0
        while True:
            head = fi.read(4)
            if not head:
                break
            (n,) = struct.unpack(">I", head)
            nonce = fi.read(12)
            fo.write(aes.decrypt(nonce, fi.read(n), f"{name}|{i}".encode()))
            i += 1
