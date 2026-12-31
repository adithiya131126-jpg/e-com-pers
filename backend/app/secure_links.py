"""Purpose-bound signed tokens for account and campaign links."""

from datetime import datetime, timedelta, timezone

import jwt


class InvalidSignedLink(ValueError):
    pass


def sign_link(secret: str, purpose: str, claims: dict, lifetime: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({
        **claims, "purpose": purpose,
        "iat": now, "exp": now + lifetime,
        "iss": "streetlane-links",
    }, secret, algorithm="HS256")


def verify_link(secret: str, token: str, purpose: str) -> dict:
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], issuer="streetlane-links")
    except jwt.PyJWTError:
        raise InvalidSignedLink("This link is invalid or expired.") from None
    if claims.get("purpose") != purpose:
        raise InvalidSignedLink("This link is invalid or expired.")
    return claims
