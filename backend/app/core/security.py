import os
import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional
from app.core.config import settings

def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")

def b64url_decode(s: str) -> bytes:
    padding = "=" * (4 - len(s) % 4) if len(s) % 4 else ""
    return base64.urlsafe_b64decode(s + padding)

def hash_password(password: str) -> str:
    """Generate salted PBKDF2-HMAC-SHA256 password hash."""
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${key.hex()}"

def verify_password(password: str, hashed: str) -> bool:
    """Verify password against salted PBKDF2-HMAC-SHA256 hash using constant-time comparison."""
    try:
        salt, expected_hex = hashed.split("$", 1)
        key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(key.hex(), expected_hex)
    except Exception:
        return False

def create_access_token(
    payload: Dict[str, Any],
    expires_hours: Optional[int] = None,
    issued_at: Optional[float] = None,
) -> str:
    """Create signed HS256 JWT with unique jti identifier."""
    exp_hours = expires_hours or settings.JWT_EXPIRE_HOURS
    now = round(issued_at if issued_at is not None else time.time(), 6)
    jti = payload.get("jti") or secrets.token_hex(16)
    token_payload = {
        **payload,
        "jti": jti,
        "iat": now,
        "exp": round(now + (exp_hours * 3600), 6)
    }
    
    header = {"alg": settings.JWT_ALGORITHM, "typ": "JWT"}
    h_b64 = b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = b64url_encode(json.dumps(token_payload, separators=(",", ":")).encode("utf-8"))
    
    signing_input = f"{h_b64}.{p_b64}".encode("utf-8")
    sig = hmac.new(settings.JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = b64url_encode(sig)
    
    return f"{h_b64}.{p_b64}.{sig_b64}"

def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and verify signed HS256 JWT with strict claim and algorithm validation."""
    if not token or not isinstance(token, str):
        raise ValueError("Token must be a non-empty string")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid token format")
    
    h_b64, p_b64, sig_b64 = parts
    try:
        header = json.loads(b64url_decode(h_b64).decode("utf-8"))
    except Exception:
        raise ValueError("Invalid token header")

    # Algorithm allowlist enforcement
    if header.get("alg") != settings.JWT_ALGORITHM:
        raise ValueError("Unsupported or invalid token algorithm")
    if header.get("typ") != "JWT":
        raise ValueError("Invalid token type")

    signing_input = f"{h_b64}.{p_b64}".encode("utf-8")
    expected_sig = hmac.new(settings.JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    
    if not hmac.compare_digest(b64url_encode(expected_sig), sig_b64):
        raise ValueError("Invalid token signature")
    
    try:
        payload = json.loads(b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        raise ValueError("Invalid token payload")
    
    now = time.time()

    # 1. Mandatory claims presence
    required_claims = ["exp", "iat", "sub", "jti"]
    for claim in required_claims:
        if claim not in payload:
            raise ValueError(f"Token missing mandatory claim: {claim}")

    # 2. Expiration (exp) validation
    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        raise ValueError("Invalid expiration claim format")
    if exp < now:
        raise ValueError("Token has expired")

    # 3. Issued at (iat) validation
    iat = payload.get("iat")
    if isinstance(iat, bool) or not isinstance(iat, (int, float)):
        raise ValueError("Invalid issued-at claim format")
    if iat > now + 60:
        raise ValueError("Token issued in the future")
    if iat > exp:
        raise ValueError("Token issue time cannot be after expiration time")

    # 3b. Optional Not-Before (nbf) validation
    if "nbf" in payload:
        nbf = payload.get("nbf")
        if isinstance(nbf, bool) or not isinstance(nbf, (int, float)):
            raise ValueError("Invalid not-before claim format")
        if nbf > now + 60:
            raise ValueError("Token is not yet valid (nbf)")

    # 4. Subject (sub) validation
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise ValueError("Token missing subject identity")

    # 5. Unique token identifier (jti) validation
    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise ValueError("Token missing unique token identifier (jti)")

    return payload


import logging
from typing import Dict, Any, Optional
from fastapi import HTTPException, status
from app.core.config import settings

logger = logging.getLogger("lensframe.security")

class RateLimiterServiceError(HTTPException):
    """Controlled service error raised when persistent rate limiting is unavailable in production."""
    def __init__(self, detail: str = "Rate limiting service temporarily unavailable. Request blocked for security."):
        super().__init__(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)

# --- Rate Limiting Helper ---
class RateLimiter:
    """In-memory rate limiter with sliding window."""
    def __init__(self, max_requests: int = 10, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests: Dict[str, list] = {}

    def is_allowed(self, key: str) -> bool:
        now = time.time()
        cutoff = now - self.window_seconds
        timestamps = [t for t in self.requests.get(key, []) if t > cutoff]
        if len(timestamps) >= self.max_requests:
            self.requests[key] = timestamps
            return False
        timestamps.append(now)
        self.requests[key] = timestamps
        return True

    def reset(self, key: str) -> None:
        self.requests.pop(key, None)

class PersistentRateLimiter:
    """Production rate limiter backed by SQLite persistence for multi-worker support.

    Security Contract:
    - In production (ENVIRONMENT=production), persistence failures fail CLOSED by raising
      RateLimiterServiceError (HTTP 503). Authentication and sensitive actions are NEVER allowed
      to bypass rate limits or silently switch to uncoordinated in-memory storage.
    - In development/testing environments (or when explicitly permitted via allow_fallback=True),
      in-memory sliding window fallback is permitted to enable local testing and resilience.
    """
    def __init__(
        self,
        max_requests: int = 10,
        window_seconds: int = 60,
        allow_fallback: Optional[bool] = None
    ):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._allow_fallback = allow_fallback
        self._memory_fallback = RateLimiter(max_requests, window_seconds)

    @property
    def is_production(self) -> bool:
        env = getattr(settings, "ENVIRONMENT", "").lower()
        return env == "production" or os.getenv("ENVIRONMENT", "").lower() == "production"

    @property
    def fallback_enabled(self) -> bool:
        # Production environment restrictions take absolute precedence:
        # Production must NEVER use in-memory fallback under ANY circumstances,
        # even if allow_fallback=True was explicitly provided.
        if self.is_production:
            return False
        # In non-production (development/testing), fallback is allowed when explicitly permitted
        # or enabled by default in development mode.
        if self._allow_fallback is not None:
            return self._allow_fallback
        return True

    def is_allowed(self, key: str) -> bool:
        try:
            from app.db import repository
            return repository.check_and_record_rate_limit(key, self.max_requests, self.window_seconds)
        except Exception as e:
            # Safe logging: Log only exception class name without exposing SQL statements, internal paths, or credentials
            err_type = type(e).__name__
            logger.error("Persistent rate limiter storage operation failed: %s", err_type)

            if not self.fallback_enabled:
                # Production fail-closed requirement:
                # Do NOT silently switch to in-memory rate limiter.
                # Raise controlled service error to block unmetered access.
                raise RateLimiterServiceError(
                    detail="Authentication rate limiting service temporarily unavailable. Request blocked for security."
                )

            # In development/testing environments only: log warning and use in-memory fallback
            logger.warning("Rate limiter falling back to in-memory storage (permitted in non-production mode): %s", err_type)
            return self._memory_fallback.is_allowed(key)

    def reset(self, key: str) -> None:
        try:
            from app.db import repository
            repository.reset_rate_limit(key)
        except Exception as e:
            err_type = type(e).__name__
            logger.error("Persistent rate limiter reset operation failed: %s", err_type)

        if self.fallback_enabled:
            self._memory_fallback.reset(key)

# Rate limiters
login_rate_limiter = PersistentRateLimiter(max_requests=5, window_seconds=300) # 5 attempts per 5 minutes
public_submission_rate_limiter = PersistentRateLimiter(max_requests=10, window_seconds=60) # 10 submissions per minute

