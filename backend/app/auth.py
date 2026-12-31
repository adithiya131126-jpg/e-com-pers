"""Password hashing, signed access tokens, and file-store-backed account services."""

import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
password_hasher = PasswordHasher()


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
        if not user or not user.get("password_hash"):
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
        if not user or user.get("role") not in {"admin", "owner"}:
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
        if not user or user.get("role") != claims.get("role") or int(user.get("token_version", 0)) != int(claims.get("token_version", 0)):
            raise AuthError("Account is not authorized for this request.")
        return {"id": user["id"], "email": user["email"], "name": user.get("name", ""), "role": user["role"], "tenant_id": user.get("tenant_id"), "email_verified": user.get("email_verified", True)}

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
