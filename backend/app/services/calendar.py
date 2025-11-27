from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from app.config import get_settings
from app.utils.security import decrypt_token, encrypt_token

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


def _settings():
    return get_settings()


def _redirect_uri() -> str:
    settings = _settings()
    if not settings.GOOGLE_REDIRECT_URI:
        raise ValueError("GOOGLE_REDIRECT_URI is not configured")
    return settings.GOOGLE_REDIRECT_URI


def _client_config() -> dict[str, Any]:
    settings = _settings()
    return {
        "web": {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "project_id": "crossmeeting",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
        }
    }


def _build_flow(state: str | None = None) -> Flow:
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = _redirect_uri()
    return flow


def generate_authorization_url(state: str) -> str:
    flow = _build_flow(state)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return auth_url


def exchange_code_for_tokens(code: str) -> dict[str, Any]:
    flow = _build_flow()
    flow.fetch_token(code=code)
    credentials = flow.credentials
    if not credentials.refresh_token:
        raise ValueError("Google did not return a refresh token")
    ciphertext, iv = encrypt_token(credentials.refresh_token)

    return {
        "access_token": credentials.token,
        "refresh_token_cipher": ciphertext,
        "refresh_token_iv": iv,
        "expires_at": credentials.expiry,
    }


def credentials_from_user(user: Mapping[str, Any]) -> Credentials | None:
    access_token = user.get("google_access_token")
    if not access_token:
        return None

    refresh_token_bytes = user.get("google_refresh_token")
    iv_bytes = user.get("google_refresh_token_iv")
    if not refresh_token_bytes or not iv_bytes:
        return None

    refresh_token = decrypt_token(bytes(refresh_token_bytes), bytes(iv_bytes))

    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=_settings().GOOGLE_CLIENT_ID,
        client_secret=_settings().GOOGLE_CLIENT_SECRET,
        scopes=SCOPES,
    )

    expires_at = user.get("google_access_token_expires_at")
    if expires_at:
        creds.expiry = expires_at

    return creds


def refresh_credentials_if_needed(user: Mapping[str, Any]) -> tuple[Credentials | None, bool]:
    creds = credentials_from_user(user)
    if not creds:
        return None, False

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        return creds, True
    return creds, False


def build_calendar_service(credentials: Credentials):
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)

