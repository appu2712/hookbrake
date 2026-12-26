"""Approvals for a gated action: out of band, bound to one action, single use.

The spec (§7) ranks two channels. A paired device is the real boundary, because its key is not on
this machine. The fallback is a passphrase the machine does not store, checked here at a terminal,
which is the sudo model: it holds because the secret is in the user's head.

What this build implements is the fallback, and the limit is stated rather than implied: the approval
row lives in the provenance database, and an agent running as the same user can write to that file.
So the passphrase path is a speed bump against a model that has not read the source, not a boundary
against one that has. The device path is where the boundary would come from, and it is not in this
build. Nothing else in the design rests on the row being unforgeable: the gate stops the action either
way, and the approval only decides whether the user meant it.
"""
from __future__ import annotations

import getpass
import hashlib
import os
import secrets
import time
from typing import Optional, Tuple

from .provenance_store import ProvenanceStore

DEFAULT_EXPIRY_MINUTES = 15
_SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32)


def _hash(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, **_SCRYPT)


def init_verifier(store: ProvenanceStore, passphrase: str) -> None:
    salt = secrets.token_bytes(16)
    store.set_verifier(salt.hex(), _hash(passphrase, salt).hex())


def check_passphrase(store: ProvenanceStore, passphrase: str) -> bool:
    verifier = store.get_verifier()
    if not verifier:
        return False
    salt_hex, expected = verifier
    try:
        return secrets.compare_digest(_hash(passphrase, bytes.fromhex(salt_hex)).hex(), expected)
    except Exception:  # noqa: BLE001 - a corrupt verifier is a refusal, not a crash
        return False


def create_request(store: ProvenanceStore, session_id: str, digest: str, reason: str,
                   expiry_minutes: int = DEFAULT_EXPIRY_MINUTES) -> str:
    request_id = secrets.token_hex(8)
    store.create_approval(request_id, session_id, digest, time.time() + expiry_minutes * 60, reason)
    return request_id


def approve(store: ProvenanceStore, request_id: str, passphrase: Optional[str] = None) -> Tuple[bool, str]:
    """Approve one request. Returns (ok, message)."""
    record = store.approval(request_id)
    if not record:
        return False, f"No approval request {request_id}."
    if record["consumed"]:
        return False, f"Request {request_id} was already used."
    if record["expires"] <= time.time():
        return False, f"Request {request_id} expired. Re-issue the command and approve the new request."
    if not store.get_verifier():
        return False, ("No approval passphrase is set on this machine. Set one with "
                       "`hookbrake approve --init`, then approve this request.")
    phrase = passphrase if passphrase is not None else getpass.getpass("HookBrake approval passphrase: ")
    if not check_passphrase(store, phrase):
        return False, "That passphrase does not match. Nothing was approved."
    if not store.mark_approved(request_id):
        return False, f"Request {request_id} could not be approved (it may have just been used)."
    return True, (f"Approved {request_id} for one action: {record['reason'] or 'the gated command'}. "
                  f"It expires at {time.strftime('%H:%M', time.localtime(record['expires']))} and cannot be reused.")


def pending(store: ProvenanceStore, session_id: Optional[str] = None):
    return [r for r in store.pending(session_id) if r["expires"] > time.time()]
