"""Envelope encryption for stored provider credentials (ADR-0053).

Each value gets its own random 256-bit data key; the value is sealed with AES-GCM under that key,
and the data key is sealed under the master key ATHENA_SECRETS_KEY. The tenant and provider are
bound in as associated data, so a sealed value cannot be replayed into another row.
Layout: version (1 byte) | key nonce (12) | sealed data key (48) | value nonce (12) | sealed value.
"""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = 1


class SecretsUnavailable(Exception):
    """No usable master key is configured, so stored credentials cannot be read or written."""


class SecretCorrupt(Exception):
    """A stored value did not decrypt: wrong master key, wrong row, or tampering."""


def parse_master_key(encoded: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(encoded.strip() + "=" * (-len(encoded.strip()) % 4))
    except (binascii.Error, ValueError) as exc:
        raise SecretsUnavailable("ATHENA_SECRETS_KEY is not base64") from exc
    if len(key) != 32:
        raise SecretsUnavailable("ATHENA_SECRETS_KEY must decode to 32 bytes")
    return key


def new_master_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def seal(master: bytes, plaintext: str, aad: bytes) -> bytes:
    data_key = AESGCM.generate_key(bit_length=256)
    key_nonce, value_nonce = os.urandom(12), os.urandom(12)
    sealed_key = AESGCM(master).encrypt(key_nonce, data_key, aad)
    sealed_value = AESGCM(data_key).encrypt(value_nonce, plaintext.encode(), aad)
    return bytes([VERSION]) + key_nonce + sealed_key + value_nonce + sealed_value


def unseal(master: bytes, blob: bytes, aad: bytes) -> str:
    if not blob or blob[0] != VERSION or len(blob) < 1 + 12 + 48 + 12 + 16:
        raise SecretCorrupt("unknown format")
    key_nonce, sealed_key = blob[1:13], blob[13:61]
    value_nonce, sealed_value = blob[61:73], blob[73:]
    try:
        data_key = AESGCM(master).decrypt(key_nonce, sealed_key, aad)
        return AESGCM(data_key).decrypt(value_nonce, sealed_value, aad).decode()
    except InvalidTag as exc:
        raise SecretCorrupt("value did not decrypt") from exc
