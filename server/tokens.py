"""JSON web tokens, as Glacier passes them around.

Glacier's client proves who it is with an EA access token: a JWT
from accounts.ea.com, sent in the Blaze login's TOKN and again to
the gateway's viaJWT. The gateway answers with a token of its own,
which the client then sends as a bearer on every call.

Nothing here verifies a signature. The server trusts whatever the
client presents, as it trusts Kingston's auth codes, and the tokens
it mints are signed with a key nobody checks.
"""
import base64
import hashlib
import hmac
import json
import time
import uuid

# only this server reads what it signs
SIGNING_KEY = b"glacier-local"
GATEWAY_ISSUER = "bf6-mp-cgw.ops.dice.se"
TENANCY = "prod_default-prod_default-santiago-common"
GATEWAY_CLIENT = "GLACIER_GW_BK_OL_SERVER"
NUCLEUS_CLIENT = "GLACIER_STEAM_CLIENT"
PRODUCT = "5lkt"
GATEWAY_LIFETIME = 4 * 3600
PERSONA_LIFETIME = 30 * 24 * 3600


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def claims(token: str) -> dict:
    """The payload of a JWT, unverified, or {} for anything else."""
    parts = (token or "").split(".")
    if len(parts) < 2:
        return {}
    try:
        found = json.loads(_unb64(parts[1]))
    except (ValueError, UnicodeDecodeError):
        return {}
    return found if isinstance(found, dict) else {}


def mint(payload: dict, alg: str = "HS256") -> str:
    header = {"typ": "JWT", "alg": alg}
    if alg != "HS256":
        header["kid"] = "local"
    body = (_b64(json.dumps(header, separators=(",", ":")).encode())
            + "." + _b64(json.dumps(payload, separators=(",", ":")).encode()))
    signature = hmac.new(SIGNING_KEY, body.encode("ascii"),
                         hashlib.sha256).digest()
    return body + "." + _b64(signature)


def bearer(headers) -> str:
    """The token in an Authorization header, or ''."""
    value = (headers or {}).get("authorization", "")
    scheme, _, token = value.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def account_of(token: str) -> tuple:
    """The platform account an EA token names, as (key, name, platform).

    The Steam persona carries the Steam id as its external reference,
    which is what stays the same across launches; the Nucleus user id
    stands in when there is none.
    """
    nexus = claims(token).get("nexus") or {}
    personas = nexus.get("psif") or []
    platform = str(nexus.get("pty") or nexus.get("pltyp") or "")
    wanted = platform.lower()
    chosen = next((p for p in personas if p.get("ns") == wanted),
                  personas[0] if personas else {})
    key = str(chosen.get("extref") or nexus.get("uid") or "")
    name = str(chosen.get("nic") or chosen.get("dis") or "")
    return key, name, platform


def nucleus_token(session) -> str:
    """An access token shaped like accounts.ea.com's, for /connect/token."""
    now = int(time.time())
    persona = session.persona
    account = session.account
    return mint({
        "iss": "accounts.ea.com",
        "jti": uuid.uuid4().hex,
        "azp": NUCLEUS_CLIENT,
        "iat": now,
        "exp": now + GATEWAY_LIFETIME,
        "ver": 1,
        "nexus": {
            "cli": NUCLEUS_CLIENT,
            "prd": PRODUCT,
            "pid": str(account.nucleus_id),
            "uid": str(account.nucleus_id),
            "psid": persona.persona_id,
            "pty": account.platform_name,
            "pltyp": account.platform_name,
            "psif": [{
                "id": persona.persona_id,
                "ns": account.platform_name.lower(),
                "dis": persona.name,
                "nic": persona.name,
                "extref": account.platform_account_id,
            }],
        },
    }, alg="RS256")


def gateway_token(session, session_id: str, version: str = "") -> str:
    """What viaJWT hands back, carried as a bearer from then on.

    `sid` is the session id this server looks the caller up by.
    """
    now = int(time.time())
    persona = session.persona
    account = session.account
    return mint({
        "iss": GATEWAY_ISSUER,
        "sub": str(account.nucleus_id),
        "aud": GATEWAY_ISSUER,
        "exp": now + GATEWAY_LIFETIME,
        "nbf": now,
        "iat": now,
        "jti": session_id,
        "pla": {
            "uid": account.nucleus_id,
            "psid": persona.persona_id,
            "plt": account.platform_name,
            "udg": False,
            "cty": account.country,
            "lan": account.locale[:2],
            "loc": f"{account.locale[:2]}-{account.locale[2:4]}",
            "dis": persona.name,
        },
        "ses": {
            "cli": GATEWAY_CLIENT,
            "ptv": version,
            "tty": "NONE",
            "prd": PRODUCT,
            "ten": TENANCY,
        },
        "sid": session_id,
    }, alg="RS256")


def persona_token(session) -> str:
    """The short persona token viaJWT returns beside the gateway one."""
    now = int(time.time())
    return mint({"exp": now + PERSONA_LIFETIME, "iat": now,
                 "personaId": session.persona.persona_id})


def session_id_of(token: str) -> str:
    """The session a gateway token was minted for, or ''."""
    found = claims(token)
    if found.get("iss") != GATEWAY_ISSUER:
        return ""
    return str(found.get("sid") or "")
