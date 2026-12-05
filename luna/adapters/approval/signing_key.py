"""Signing_Key_Approver: default adapter of the Approver_Port (Requirement 2, D1, D2).

- Ed25519 over `b"luna-approval-v1\\n" + canonical_json(payload)`.
- Private key wrapped with scrypt (n=2^17, r=8, p=1) + AES-256-GCM; the associated
  data is the Key_Fingerprint, so editing the fingerprint in the key file breaks decryption.
- Key_Fingerprint: `SHA256:` + 64 hex of SHA-256 over the 32 raw public-key bytes.
- Public keys of approvers live in `luna-approvers.json` (committed); `label` there is
  the verified identity written to the Audit_Trail.

The passphrase is read only through the injected secret reader (console device).
If the passphrase variable named in `env.PASSPHRASE_VAR` is set, the adapter
refuses to sign (2.15).

Addresses Pain Points: A-01, O-05.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from luna.core.errors import ApproverKeyNotRegisteredError
from luna.core.persistence import atomic_write_text
from luna.core.ports.approver import (
    ApprovalCredential,
    ApprovalRequest,
    Approver,
    ApproverUnavailableError,
    CredentialInvalidError,
    CredentialPayload,
    VerifiedCredential,
    format_utc,
    signing_message,
)
from luna.settings import PASSPHRASE_VAR, LunaSettings
from luna.settings_context import current as current_settings

DEFAULT_SCRYPT_N = 2**17
SCRYPT_R = 8
SCRYPT_P = 1
MIN_PASSPHRASE_LENGTH = 12
DEFAULT_INTERACTIVE_TTL_SECONDS = 300


class SecretReader(Protocol):
    def read_secret(self, prompt: str) -> str: ...


def fingerprint_of(public_raw: bytes) -> str:
    return "SHA256:" + hashlib.sha256(public_raw).hexdigest()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def _public_raw(public_key: Ed25519PublicKey) -> bytes:
    return public_key.public_bytes(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))


def passphrase_in_environment() -> bool:
    """True when the process environment hands over a passphrase (2.15); read when called."""
    return current_settings().passphrase_env_present()


class SigningKeyApprover(Approver):
    interactive_channel = "signed_key"

    def __init__(
        self,
        *,
        secret_reader: SecretReader,
        key_file: Path | None = None,
        approvers_file: Path | None = None,
        passphrase_env_present: Callable[[], bool] | None = None,
        settings: LunaSettings | None = None,
        scrypt_n: int = DEFAULT_SCRYPT_N,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.secret_reader = secret_reader
        self.key_file = Path(key_file) if key_file is not None else (settings or current_settings()).approver_key_file()
        self.approvers_file = (
            Path(approvers_file) if approvers_file is not None else (settings or current_settings()).approvers_file()
        )
        self._passphrase_env_present = passphrase_env_present or (
            settings.passphrase_env_present if settings is not None else passphrase_in_environment
        )
        self.scrypt_n = int(scrypt_n)
        self._clock = clock or (lambda: datetime.now(UTC))

    # ----- key management ---------------------------------------------------------------

    def _refuse_env_passphrase(self) -> None:
        if self._passphrase_env_present():
            raise ApproverUnavailableError(
                f"{PASSPHRASE_VAR} is set: Luna refuses to use a passphrase passed through the "
                "environment. Unset it and type the passphrase on the console."
            )

    def generate_key(self, label: str, *, force: bool = False) -> str:
        """Create a key pair, ask the passphrase twice, write the encrypted key file. Returns the fingerprint."""
        self._refuse_env_passphrase()
        clean_label = (label or "").strip()
        if not clean_label:
            raise ValueError("Approver label cannot be empty.")
        if self.key_file.exists() and not force:
            raise FileExistsError(f"Key file already exists: {self.key_file}. Use --force to overwrite.")
        first = self.secret_reader.read_secret("New approver passphrase: ")
        if len(first) < MIN_PASSPHRASE_LENGTH:
            raise ValueError(f"Passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters.")
        second = self.secret_reader.read_secret("Repeat passphrase: ")
        if first != second:
            raise ValueError("Passphrases do not match.")

        private_key = Ed25519PrivateKey.generate()
        public_raw = _public_raw(private_key.public_key())
        private_raw = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        fingerprint = fingerprint_of(public_raw)
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(12)
        kek = _derive(first, salt, self.scrypt_n, SCRYPT_R, SCRYPT_P)
        ciphertext = AESGCM(kek).encrypt(nonce, private_raw, fingerprint.encode("ascii"))
        document = {
            "version": 1,
            "algorithm": "ed25519",
            "label": clean_label,
            "public_key": _b64(public_raw),
            "fingerprint": fingerprint,
            "kdf": {"name": "scrypt", "n": self.scrypt_n, "r": SCRYPT_R, "p": SCRYPT_P, "salt": _b64(salt)},
            "cipher": {"name": "aes-256-gcm", "nonce": _b64(nonce), "ciphertext": _b64(ciphertext)},
            "created_at": format_utc(self._clock()),
        }
        self.key_file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.key_file, json.dumps(document, indent=2))
        if os.name != "nt":
            os.chmod(self.key_file, 0o600)
        return fingerprint

    def _load_key_document(self) -> dict[str, Any]:
        if not self.key_file.is_file():
            raise ApproverUnavailableError(
                f"No approver key file at {self.key_file}. Run `luna approver keygen` first."
            )
        try:
            data = json.loads(self.key_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ApproverUnavailableError(f"Approver key file is unreadable: {type(exc).__name__}.") from exc
        if not isinstance(data, dict) or data.get("algorithm") != "ed25519":
            raise ApproverUnavailableError("Approver key file has an unsupported format.")
        return data

    def public_entry(self, label: str | None = None) -> dict[str, Any]:
        doc = self._load_key_document()
        public_raw = _unb64(str(doc["public_key"]))
        return {
            "label": (label or str(doc.get("label", ""))).strip(),
            "algorithm": "ed25519",
            "public_key": _b64(public_raw),
            "fingerprint": fingerprint_of(public_raw),
            "registered_at": format_utc(self._clock()),
        }

    def _read_registry(self) -> list[dict[str, Any]]:
        if not self.approvers_file.is_file():
            return []
        try:
            data = json.loads(self.approvers_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        approvers = data.get("approvers") if isinstance(data, dict) else None
        return [a for a in approvers or [] if isinstance(a, dict)]

    def register(self, label: str | None = None) -> dict[str, Any]:
        """Write this key's public key into `luna-approvers.json` (no passphrase, see OD-1)."""
        entry = self.public_entry(label)
        if not entry["label"]:
            raise ValueError("Approver label cannot be empty.")
        approvers = [a for a in self._read_registry() if a.get("fingerprint") != entry["fingerprint"]]
        approvers.append(entry)
        self.approvers_file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.approvers_file, json.dumps({"version": 1, "approvers": approvers}, indent=2))
        return entry

    def registered(self) -> list[dict[str, Any]]:
        return [
            {"label": str(a.get("label", "")), "fingerprint": str(a.get("fingerprint", ""))}
            for a in self._read_registry()
        ]

    # ----- Approver_Port ----------------------------------------------------------------

    def _unlock(self) -> tuple[Ed25519PrivateKey, str]:
        self._refuse_env_passphrase()
        doc = self._load_key_document()
        passphrase = self.secret_reader.read_secret("Approver passphrase: ")
        try:
            kdf = doc["kdf"]
            cipher = doc["cipher"]
            fingerprint = str(doc["fingerprint"])
            kek = _derive(passphrase, _unb64(kdf["salt"]), int(kdf["n"]), int(kdf["r"]), int(kdf["p"]))
            private_raw = AESGCM(kek).decrypt(
                _unb64(cipher["nonce"]), _unb64(cipher["ciphertext"]), fingerprint.encode("ascii")
            )
            private_key = Ed25519PrivateKey.from_private_bytes(private_raw)
        except InvalidTag as exc:
            raise ApproverUnavailableError(
                "Could not unlock the approver key: wrong passphrase or altered key file."
            ) from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ApproverUnavailableError(f"Approver key file is malformed: {type(exc).__name__}.") from exc
        if fingerprint_of(_public_raw(private_key.public_key())) != fingerprint:
            raise ApproverUnavailableError("Approver key file fingerprint does not match its key.")
        return private_key, fingerprint

    def issue(self, request: ApprovalRequest, *, ttl_seconds: int | None) -> ApprovalCredential:
        private_key, fingerprint = self._unlock()
        issued = self._clock()
        if request.purpose == "baseline":
            expires_at = None
        else:
            ttl = DEFAULT_INTERACTIVE_TTL_SECONDS if ttl_seconds is None else int(ttl_seconds)
            if ttl <= 0:
                raise ValueError("ttl_seconds must be > 0 for an approval credential.")
            expires_at = format_utc(issued + timedelta(seconds=ttl))
        payload = CredentialPayload(
            purpose=request.purpose,
            object_type=request.object_type,
            object_id=request.object_id,
            content_sha256=request.content_sha256,
            issued_at=format_utc(issued),
            expires_at=expires_at,
            key_fingerprint=fingerprint,
            nonce=secrets.token_hex(16),
        )
        signature = private_key.sign(signing_message(payload))
        return ApprovalCredential(payload=payload, signature=_b64(signature))

    def verify(self, credential: ApprovalCredential) -> VerifiedCredential:
        wanted = credential.payload.key_fingerprint
        entry = next((a for a in self._read_registry() if a.get("fingerprint") == wanted), None)
        if entry is None:
            raise ApproverKeyNotRegisteredError(
                f"No registered public key with fingerprint {wanted} in {self.approvers_file}."
            )
        try:
            public_raw = _unb64(str(entry["public_key"]))
            public_key = Ed25519PublicKey.from_public_bytes(public_raw)
            signature = _unb64(credential.signature)
        except (KeyError, ValueError) as exc:
            raise CredentialInvalidError(f"Malformed key or signature: {type(exc).__name__}.") from exc
        if fingerprint_of(public_raw) != wanted:
            raise CredentialInvalidError("Registered entry fingerprint does not match its public key.")
        try:
            public_key.verify(signature, signing_message(credential.payload))
        except InvalidSignature as exc:
            raise CredentialInvalidError("Signature does not verify.") from exc
        return VerifiedCredential(
            payload=credential.payload, key_fingerprint=wanted, approver_label=str(entry.get("label", ""))
        )


def default_signing_key_approver(
    *,
    workspace: Path | None = None,
    timeout_seconds: float | None = None,
    settings: LunaSettings | None = None,
) -> SigningKeyApprover:
    """The default adapter wired at CLI/MCP start-up."""
    from luna.adapters.approval.console_secret import DEFAULT_TIMEOUT_SECONDS, ConsoleSecretReader

    reader = ConsoleSecretReader(timeout_seconds=timeout_seconds or DEFAULT_TIMEOUT_SECONDS)
    env = settings or current_settings()
    return SigningKeyApprover(
        secret_reader=reader,
        key_file=env.approver_key_file(),
        approvers_file=env.approvers_file(workspace),
        settings=env,
    )


__all__ = [
    "DEFAULT_SCRYPT_N",
    "MIN_PASSPHRASE_LENGTH",
    "SigningKeyApprover",
    "default_signing_key_approver",
    "fingerprint_of",
]
