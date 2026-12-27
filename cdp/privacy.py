"""Privacy utilities: keyed HMAC pseudonymisation and per-patient date shifting."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import date, timedelta
from pathlib import Path


def load_or_create_key(key_path: Path) -> bytes:
    """Load an existing HMAC secret key or generate a new 256-bit key outside the repo."""
    if key_path.exists():
        data = key_path.read_bytes()
        if len(data) < 16:
            raise ValueError(f"Key file {key_path} is too short (<16 bytes).")
        return data
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    key_path.write_bytes(key)
    return key


def pseudonymise_id(key: bytes, raw_id: str, prefix: str = "pat") -> str:
    """Return a stable, keyed HMAC-SHA256 pseudonym for an identifier."""
    digest = hmac.new(key, f"{prefix}:{raw_id}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{prefix}_{digest[:16]}"


def patient_shift_days(key: bytes, raw_patient_id: str, max_shift: int = 180) -> int:
    """Compute a deterministic non-zero date shift in [-max_shift, +max_shift] days per patient."""
    if max_shift <= 0:
        return 0
    digest = hmac.new(key, f"shift:{raw_patient_id}".encode("utf-8"), hashlib.sha256).digest()
    raw_int = int.from_bytes(digest[:4], "big")
    span = 2 * max_shift
    offset = (raw_int % span) - max_shift
    return offset if offset != 0 else max_shift


def shift_iso_date(iso_str: str | None, shift_days: int) -> str | None:
    """Shift an ISO YYYY-MM-DD date string by shift_days."""
    if not iso_str:
        return None
    d = date.fromisoformat(iso_str)
    return (d + timedelta(days=shift_days)).isoformat()
