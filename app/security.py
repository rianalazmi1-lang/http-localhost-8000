"""Keamanan aplikasi: autentikasi admin, token HMAC, dan perlindungan privasi PII."""

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException, status

from app.config import ADMIN_PASSWORD, ADMIN_USERNAME, APP_SECRET_KEY, TOKEN_EXPIRE_SECONDS


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash password menggunakan PBKDF2-HMAC-SHA256."""
    use_salt = salt or hashlib.sha256(APP_SECRET_KEY.encode("utf-8")).hexdigest()[:16]
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), use_salt.encode("utf-8"), 100_000)
    return f"{use_salt}${dk.hex()}"


def verify_password(plain_password: str, expected_username: str, username: str) -> bool:
    """Verifikasi kredensial admin secara constant-time."""
    if not hmac.compare_digest(username, expected_username):
        return False
    expected_hash = hash_password(ADMIN_PASSWORD)
    provided_hash = hash_password(plain_password)
    return hmac.compare_digest(expected_hash, provided_hash)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(username: str) -> str:
    """Membuat token sesi admin bertanda tangan HMAC-SHA256."""
    payload = {
        "sub": username,
        "role": "admin",
        "iat": int(time.time()),
        "exp": int(time.time()) + TOKEN_EXPIRE_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(APP_SECRET_KEY.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> Dict[str, Any]:
    """Memvalidasi tanda tangan dan masa berlaku token admin."""
    try:
        parts = token.split(".")
        if len(parts) != 2:
            raise ValueError("Format token tidak valid")
        payload_b64, sig_b64 = parts
        expected_sig = hmac.new(
            APP_SECRET_KEY.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_b64url_encode(expected_sig), sig_b64):
            raise ValueError("Tanda tangan token tidak valid")
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("Token kedaluwarsa")
        return payload
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi admin tidak valid atau telah berakhir. Silakan login kembali.",
        ) from exc


def require_admin(authorization: Optional[str] = Header(default=None)) -> str:
    """Dependency FastAPI untuk membatasi akses endpoint administrator."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autentikasi administrator diperlukan.",
        )
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    return str(payload["sub"])


_NIK_KK_REGEX = re.compile(r"\b\d{16}\b")


def sanitize_pii(text: str) -> str:
    """Menyamarkan angka 16 digit (NIK/KK) agar tidak tersimpan atau tampil terbuka."""
    if not text:
        return ""
    return _NIK_KK_REGEX.sub("[DATA-PRIBADI-DISAMARKAN]", text)


def contains_sensitive_pii_request(text: str) -> bool:
    """Mendeteksi jika pertanyaan menyertakan NIK/KK 16 digit atau permintaan cek data pribadi."""
    if _NIK_KK_REGEX.search(text or ""):
        return True
    lower = (text or "").lower()
    personal_markers = [
        "cek nik",
        "cek kk",
        "status bpjs saya",
        "data pribadi saya",
        "cek kepesertaan saya",
        "nomor kk saya",
        "nik saya",
    ]
    return any(marker in lower for marker in personal_markers)
