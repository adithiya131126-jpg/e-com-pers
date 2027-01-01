"""Password hashing, signed access tokens, and file-store-backed account services."""

import hashlib
import hmac
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
password_hasher = PasswordHasher()
_refresh_session_lock = threading.RLock()
REFRESH_SESSION_TTL_DAYS = 30


class AuthError(ValueError):
    pass


class AuthService:
    def __init__(self, store, secret: str, token_minutes: int = 60):
        self.store = store
        self.secret = secret
        self.token_minutes = token_minutes

    def _require_secret(self) -> None:
        if len(self.secret) < 32:
            raise RuntimeError("JWT_SECRET_KEY must be configured with at least 32 random characters before account authentication is enabled.")

    def initialize_admin(self, email: str, password: str) -> None:
        if not email or not password:
            return
        self._require_secret()
        normalized_email = email.strip().casefold()
        users = self.store.read_collection("users")
        existing = next((user for user in users if user.get("email", "").casefold() == normalized_email), None)
        if existing:
            if existing.get("role") != "admin":
                raise RuntimeError("ADMIN_EMAIL is already registered as a customer; choose a different admin email.")
            return
        demo_profile = next((
            customer for customer in self.store.read_collection("customers")
            if customer.get("email", "").casefold() == normalized_email
        ), None)
        users.append({
            "id": demo_profile.get("id") if demo_profile else f"user-{uuid4().hex}",
            "email": normalized_email,
            "name": "STREETLANE Admin",
            "password_hash": password_hasher.hash(password),
            "role": "admin",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        self.store.write_collection("users", users)

    def register(self, email: str, password: str, name: str, marketing_consent: bool = False) -> dict:
        self._require_secret()
        normalized_email = email.strip().casefold()
        if not EMAIL_PATTERN.fullmatch(normalized_email) or len(normalized_email) > 320:
            raise AuthError("Enter a valid email address.")
        if len(password) < 12 or len(password) > 256:
            raise AuthError("Password must contain between 12 and 256 characters.")
        if not name.strip() or len(name.strip()) > 160:
            raise AuthError("Enter a name up to 160 characters.")

        users = self.store.read_collection("users")
        if any(user.get("email", "").casefold() == normalized_email for user in users):
            raise AuthError("An account with this email already exists.")
        profile = next((
            customer for customer in self.store.read_collection("customers")
            if customer.get("email", "").casefold() == normalized_email
        ), None)
        user = {
            "id": profile.get("id") if profile else f"user-{uuid4().hex}",
            "email": normalized_email,
            "name": name.strip(),
            "password_hash": password_hasher.hash(password),
            "role": "customer",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "marketing_consent": bool(marketing_consent),
            "is_active": True,
        }
        users.append(user)
        self.store.write_collection("users", users)
        consents = self.store.read_collection("marketing_consents")
        consents.append({
            "id": f"consent-{uuid4().hex}",
            "user_id": user["id"],
            "channel": "email",
            "consented": bool(marketing_consent),
            "consented_at": datetime.now(timezone.utc).isoformat() if marketing_consent else None,
            "source": "registration",
        })
        self.store.write_collection("marketing_consents", consents)
        return self._authenticated_response(user)

    def login(self, email: str, password: str) -> dict:
        self._require_secret()
        normalized_email = email.strip().casefold()
        users = self.store.read_collection("users")
        user = next((row for row in users if row.get("email", "").casefold() == normalized_email), None)
        if not user or user.get("is_active", True) is False or not user.get("password_hash"):
            raise AuthError("Email or password is incorrect.")
        try:
            password_hasher.verify(user["password_hash"], password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            raise AuthError("Email or password is incorrect.") from None
        if password_hasher.check_needs_rehash(user["password_hash"]):
            user["password_hash"] = password_hasher.hash(password)
            self.store.write_collection("users", users)
        return self._authenticated_response(user)

    def login_admin(self, email: str, password: str) -> dict:
        """Authenticate the admin UI with actionable account and password errors."""
        self._require_secret()
        normalized_email = email.strip().casefold()
        users = self.store.read_collection("users")
        user = next((row for row in users if row.get("email", "").casefold() == normalized_email), None)
        if not user or user.get("role") not in {"admin", "owner"} or user.get("is_active", True) is False:
            raise AuthError("Workspace owner account not found. Register a business workspace first.")
        if not user.get("password_hash"):
            raise AuthError("Admin password is not configured. Run backend/reset_admin.py to set it.")
        try:
            password_hasher.verify(user["password_hash"], password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            raise AuthError("Password is incorrect.") from None
        if password_hasher.check_needs_rehash(user["password_hash"]):
            user["password_hash"] = password_hasher.hash(password)
            self.store.write_collection("users", users)
        return self._authenticated_response(user)

    def _authenticated_response(self, user: dict) -> dict:
        now = datetime.now(timezone.utc)
        token = jwt.encode({
            "sub": user["id"],
            "role": user["role"],
            "tenant_id": user.get("tenant_id"),
            "token_version": int(user.get("token_version", 0)),
            "iat": now,
            "exp": now + timedelta(minutes=self.token_minutes),
            "iss": "streetlane",
        }, self.secret, algorithm="HS256")
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": self.token_minutes * 60,
            "user": {"id": user["id"], "email": user["email"], "name": user.get("name", ""), "role": user["role"], "tenant_id": user.get("tenant_id"), "email_verified": user.get("email_verified", True)},
        }

    def authenticate_token(self, token: str) -> dict:
        self._require_secret()
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"], issuer="streetlane")
        except jwt.PyJWTError:
            raise AuthError("Authentication token is invalid or expired.") from None
        user = next((row for row in self.store.read_collection("users") if row.get("id") == claims.get("sub")), None)
        if not user or user.get("is_active", True) is False or user.get("role") != claims.get("role") or int(user.get("token_version", 0)) != int(claims.get("token_version", 0)):
            raise AuthError("Account is not authorized for this request.")
        return {"id": user["id"], "email": user["email"], "name": user.get("name", ""), "role": user["role"], "tenant_id": user.get("tenant_id"), "email_verified": user.get("email_verified", True)}

    def create_refresh_session(self, user: dict) -> tuple[str, datetime]:
        """Create an opaque refresh credential and persist only its digest."""
        self._require_secret()
        if user.get("role") not in {"customer", "admin", "owner"}:
            raise AuthError("A refresh session cannot be created for this account.")
        raw_token = secrets.token_urlsafe(48)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=REFRESH_SESSION_TTL_DAYS)
        row = {
            "id": f"refresh-{uuid4().hex}",
            "user_id": str(user["id"]),
            "role": user["role"],
            "token_version": int(user.get("token_version", 0)),
            "family_id": f"family-{uuid4().hex}",
            "current_token_hash": self._refresh_digest(raw_token),
            "used_token_hashes": [],
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "last_used_at": None,
            "revoked_at": None,
        }
        with _refresh_session_lock:
            stored_user = next((row for row in self.store.read_collection("users") if str(row.get("id")) == str(user.get("id"))), None)
            if (not stored_user or stored_user.get("is_active", True) is False
                    or stored_user.get("role") != user.get("role")):
                raise AuthError("A refresh session cannot be created for this account.")
            row["token_version"] = int(stored_user.get("token_version", 0))
            sessions = self.store.read_collection("refresh_sessions")
            sessions = [session for session in sessions if self._session_expiry(session) > now]
            sessions.append(row)
            self.store.write_collection("refresh_sessions", sessions)
        return raw_token, expires_at

    def rotate_refresh_session(self, raw_token: str, expected_role: str) -> tuple[dict, str, datetime]:
        """Rotate a refresh credential once; replay revokes its entire family."""
        self._require_secret()
        if not raw_token:
            raise AuthError("Refresh session is invalid or expired.")
        digest = self._refresh_digest(raw_token)
        now = datetime.now(timezone.utc)
        with _refresh_session_lock:
            sessions = self.store.read_collection("refresh_sessions")
            session = next((row for row in sessions if hmac.compare_digest(str(row.get("current_token_hash") or ""), digest)), None)
            replay = False
            if session is None:
                session = next((row for row in sessions if any(
                    hmac.compare_digest(str(old_hash), digest) for old_hash in row.get("used_token_hashes", [])
                )), None)
                replay = session is not None
            if session is None or session.get("role") != expected_role:
                raise AuthError("Refresh session is invalid or expired.")
            if replay or session.get("revoked_at"):
                self._revoke_family(sessions, session.get("family_id"), now)
                self.store.write_collection("refresh_sessions", sessions)
                raise AuthError("Refresh session is invalid or expired.")
            expires_at = self._session_expiry(session)
            if expires_at <= now:
                session["revoked_at"] = now.isoformat()
                self.store.write_collection("refresh_sessions", sessions)
                raise AuthError("Refresh session is invalid or expired.")
            users = self.store.read_collection("users")
            user = next((row for row in users if str(row.get("id")) == str(session.get("user_id"))), None)
            if (
                not user or user.get("is_active", True) is False
                or user.get("role") != expected_role
                or int(user.get("token_version", 0)) != int(session.get("token_version", 0))
            ):
                self._revoke_family(sessions, session.get("family_id"), now)
                self.store.write_collection("refresh_sessions", sessions)
                raise AuthError("Refresh session is invalid or expired.")

            next_token = secrets.token_urlsafe(48)
            session.setdefault("used_token_hashes", []).append(session["current_token_hash"])
            session["current_token_hash"] = self._refresh_digest(next_token)
            session["last_used_at"] = now.isoformat()
            self.store.write_collection("refresh_sessions", sessions)
            return self._authenticated_response(user), next_token, expires_at

    def revoke_refresh_sessions_for_user(self, user_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with _refresh_session_lock:
            sessions = self.store.read_collection("refresh_sessions")
            changed = False
            for session in sessions:
                if str(session.get("user_id")) == str(user_id) and not session.get("revoked_at"):
                    session["revoked_at"] = now
                    changed = True
            if changed:
                self.store.write_collection("refresh_sessions", sessions)

    @staticmethod
    def _refresh_digest(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @staticmethod
    def _session_expiry(session: dict) -> datetime:
        try:
            return datetime.fromisoformat(str(session.get("expires_at", "")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return datetime.min.replace(tzinfo=timezone.utc)

    @staticmethod
    def _revoke_family(sessions: list[dict], family_id: str | None, now: datetime) -> None:
        if not family_id:
            return
        for row in sessions:
            if row.get("family_id") == family_id and not row.get("revoked_at"):
                row["revoked_at"] = now.isoformat()

    def register_tenant(self, email: str, password: str, name: str, business_name: str) -> dict:
        """Create a tenant workspace and its first owner account."""
        self._require_secret()
        normalized_email = email.strip().casefold()
        if not EMAIL_PATTERN.fullmatch(normalized_email) or len(normalized_email) > 320:
            raise AuthError("Enter a valid email address.")
        if len(password) < 12 or len(password) > 256:
            raise AuthError("Password must contain between 12 and 256 characters.")
        if not name.strip() or len(name.strip()) > 160:
            raise AuthError("Enter a name up to 160 characters.")
        if not business_name.strip() or len(business_name.strip()) > 160:
            raise AuthError("Enter a business name up to 160 characters.")
        users = self.store.read_collection("users")
        if any(user.get("email", "").casefold() == normalized_email for user in users):
            raise AuthError("An account with this email already exists.")
        tenant_id = f"tenant-{uuid4().hex}"
        tenant = {"id": tenant_id, "name": business_name.strip(), "created_at": datetime.now(timezone.utc).isoformat(), "status": "active"}
        tenants = self.store.read_collection("tenants")
        tenants.append(tenant)
        self.store.write_collection("tenants", tenants)
        user = {
            "id": f"owner-{uuid4().hex}", "tenant_id": tenant_id,
            "email": normalized_email, "name": name.strip(),
            "password_hash": password_hasher.hash(password), "role": "owner",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        users.append(user)
        self.store.write_collection("users", users)
        return self._authenticated_response(user)
