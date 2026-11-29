import hashlib
import time
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from typing import Dict, Any, Optional
from app.core.security import verify_password, hash_password, create_access_token, decode_access_token, login_rate_limiter
from app.db import repository
from app.models.admin import LoginRequest, LoginResponse, AdminOut, PasswordChangeRequest
from app.api.deps import get_current_admin

router = APIRouter(prefix="/auth", tags=["Admin Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)

@router.post("/login", response_model=LoginResponse)
def admin_login(payload: LoginRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{payload.username.strip().lower()}"

    if not login_rate_limiter.is_allowed(rate_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait 5 minutes before trying again.",
        )

    admin = repository.get_admin_by_username(payload.username.strip())
    if not admin or not verify_password(payload.password, admin["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    if not admin.get("is_active"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin account is disabled. Please contact the lead administrator.",
        )

    # Reset rate limiting counter on successful authentication
    login_rate_limiter.reset(rate_key)

    # Update last login timestamp
    repository.update_admin_last_login(admin["id"])

    # Create signed token with iat strictly greater than tokens_valid_after
    now = round(time.time(), 6)
    tokens_valid_after = admin.get("tokens_valid_after")
    if tokens_valid_after is not None and now <= float(tokens_valid_after):
        now = round(float(tokens_valid_after) + 1e-6, 6)

    token = create_access_token(
        {
            "sub": admin["username"],
            "role": admin["role"],
            "id": admin["id"],
        },
        issued_at=now,
    )

    # Log audit entry
    repository.log_activity(
        admin_username=admin["username"],
        action="LOGIN",
        entity_type="auth",
        entity_id=str(admin["id"]),
        details=f"Successful admin login from {client_ip}",
        ip_address=client_ip
    )

    admin_out = AdminOut(
        id=admin["id"],
        username=admin["username"],
        email=admin["email"],
        role=admin["role"],
        full_name=admin.get("full_name") or "",
        is_active=bool(admin.get("is_active")),
        created_at=admin["created_at"],
        last_login=admin.get("last_login")
    )

    return LoginResponse(
        token=token,
        admin=admin_out
    )

@router.get("/me", response_model=AdminOut)
def get_current_admin_profile(current_admin: Dict[str, Any] = Depends(get_current_admin)):
    return AdminOut(
        id=current_admin["id"],
        username=current_admin["username"],
        email=current_admin["email"],
        role=current_admin["role"],
        full_name=current_admin.get("full_name") or "",
        is_active=bool(current_admin.get("is_active")),
        created_at=current_admin["created_at"],
        last_login=current_admin.get("last_login")
    )

@router.post("/change-password")
def change_admin_password(
    payload: PasswordChangeRequest,
    request: Request,
    current_admin: Dict[str, Any] = Depends(get_current_admin)
):
    from app.core.config import validate_password_strength
    if not validate_password_strength(payload.new_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 12 characters long and include uppercase, lowercase, digit, and special character."
        )

    admin = repository.get_admin_by_id(current_admin["id"])
    if not admin or not verify_password(payload.current_password, admin["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    new_hash = hash_password(payload.new_password)
    repository.update_admin_password(current_admin["id"], new_hash)

    client_ip = request.client.host if request.client else ""
    repository.log_activity(
        admin_username=current_admin["username"],
        action="CHANGE_PASSWORD",
        entity_type="auth",
        entity_id=str(current_admin["id"]),
        details="Password rotated successfully",
        ip_address=client_ip
    )

    return {"success": True, "message": "Password updated successfully."}

@router.post("/logout")
def admin_logout(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    current_admin: Dict[str, Any] = Depends(get_current_admin)
):
    client_ip = request.client.host if request.client else ""
    if credentials and credentials.credentials:
        raw_token = credentials.credentials
        try:
            payload = decode_access_token(raw_token)
            jti = payload.get("jti")
            exp = payload.get("exp", int(time.time() + 86400))
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            if jti:
                revoked = repository.revoke_token(
                    jti=jti,
                    token_hash=token_hash,
                    admin_username=current_admin["username"],
                    expires_at=exp
                )
                if not revoked:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Session revocation failed. Please try again."
                    )
        except HTTPException:
            raise
        except Exception as e:
            import logging
            logger = logging.getLogger("lensframe.auth")
            logger.error("Token revocation failed during logout: %s", type(e).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Session revocation failed. Please try again."
            )

    repository.log_activity(
        admin_username=current_admin["username"],
        action="LOGOUT",
        entity_type="auth",
        entity_id=str(current_admin["id"]),
        details="Admin logged out and session token revoked",
        ip_address=client_ip
    )
    return {"success": True, "message": "Logged out successfully. Token revoked."}

