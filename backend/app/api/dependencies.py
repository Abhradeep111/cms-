from typing import Optional

from fastapi import Cookie, Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.exceptions import CredentialsException, PermissionDeniedException
from app.core.permissions import is_admin
from app.core.security import decode_access_token
from app.modules.auth.models import User
from app.modules.auth.services import AuthService

security_scheme = HTTPBearer(auto_error=False)


async def get_token_from_request(
    request: Request,
    auth_credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    authorization: Optional[str] = Header(None),
    corpx_admin_token: Optional[str] = Cookie(None),
) -> str:
    """Extract token from Authorization header, HTTPBearer scheme, or HttpOnly cookie."""
    # 1. First priority: HTTPBearer scheme (Native Swagger UI 'Authorize' button)
    if auth_credentials and auth_credentials.credentials:
        token = auth_credentials.credentials.strip()
        if token:
            return token

    # 2. Second priority: Authorization header (supports with or without 'Bearer ' prefix)
    raw_auth = authorization or request.headers.get("Authorization") or request.headers.get("authorization")
    if raw_auth:
        raw_auth = raw_auth.strip()
        if raw_auth.lower().startswith("bearer "):
            return raw_auth.split(" ", 1)[1].strip()
        if len(raw_auth) > 20 and "." in raw_auth:
            return raw_auth

    # 3. Third priority: Cookie authentication
    cookie_name = settings.COOKIE_NAME
    cookie_token = request.cookies.get(cookie_name) or corpx_admin_token
    # If the user typed the dummy parameter placeholder 'corpx_admin_token' in Swagger UI, ignore it
    if cookie_token and cookie_token.strip() != "corpx_admin_token":
        # Validate CSRF for cookie-based state-changing requests
        # Skip CSRF check if request is sent from Swagger UI /docs or /redoc
        referer = request.headers.get("referer", "")
        is_swagger_request = "/docs" in referer or "/redoc" in referer
        if not is_swagger_request and request.method in ["POST", "PUT", "PATCH", "DELETE"]:
            csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
            csrf_header = request.headers.get("X-CSRF-Token")
            if csrf_cookie and csrf_cookie != csrf_header:
                raise CredentialsException("Invalid CSRF token")
        return cookie_token

    raise CredentialsException("Authentication required")


async def get_current_user(
    token: str = Depends(get_token_from_request),
) -> User:
    """Validate token and return active user."""
    payload = decode_access_token(token)
    if not payload:
        raise CredentialsException("Invalid or expired token")

    user_id = payload.get("sub")
    if not user_id:
        raise CredentialsException("Token payload missing user identity")

    user = await AuthService.get_by_id(user_id)
    if not user:
        raise CredentialsException("User no longer exists")
    if not user.is_active:
        raise CredentialsException("User account is inactive")

    return user


async def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure user has admin permissions."""
    if not is_admin(current_user.role):
        raise PermissionDeniedException("Administrator role required")
    return current_user
