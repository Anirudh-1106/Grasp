"""LTI 1.3 tool endpoints: OIDC third-party login, resource-link launch, and the tool's JWKS.

Flow: platform -> /lti/login (iss, login_hint, ...) -> redirect to the platform's auth endpoint
with state + nonce -> platform POSTs id_token to /lti/launch -> we verify the JWT against the
platform's JWKS (issuer, audience, nonce, expiry, LTI claims), pseudonymise the user, and hand
the browser to the dashboard (staff) or the learner view with a short-lived session token.
"""

from __future__ import annotations

import secrets
import time
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from grasp.db import audit
from grasp.db.models import Learner
from grasp.privacy import pseudonymize
from grasp.services.context import CTX, DB, STAFF, Context, ensure_learner, issue_learner_token

router = APIRouter(tags=["lti"])

LTI = "https://purl.imsglobal.org/spec/lti/claim/"
STAFF_ROLES = ("Instructor", "TeachingAssistant", "ContentDeveloper", "Mentor", "Administrator")
_STATE_TTL_S = 600


class LTIState:
    """Short-lived state/nonce store. Use Redis or the DB when running more than one replica."""

    def __init__(self):
        self.pending: dict[str, tuple[str, float]] = {}
        self.used_nonces: set[str] = set()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.private_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption())
        self.kid = secrets.token_hex(8)
        self.public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {
            "kid": self.kid, "alg": "RS256", "use": "sig"}
        self.jwk_client = None   # set lazily from settings, or injected in tests

    def new(self) -> tuple[str, str]:
        now = time.time()
        self.pending = {s: v for s, v in self.pending.items() if v[1] > now}
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.pending[state] = (nonce, now + _STATE_TTL_S)
        return state, nonce

    def consume(self, state: str) -> str:
        item = self.pending.pop(state, None)
        if item is None or item[1] < time.time():
            raise HTTPException(400, "invalid or expired state")
        return item[0]


def _lti(request: Request) -> LTIState:
    if not hasattr(request.app.state, "lti"):
        request.app.state.lti = LTIState()
    return request.app.state.lti


@router.get("/lti/jwks")
def jwks(request: Request):
    return {"keys": [_lti(request).public_jwk]}


@router.api_route("/lti/login", methods=["GET", "POST"])
async def login(request: Request, c: Context = CTX):
    params = dict(request.query_params)
    if request.method == "POST":
        params.update({k: str(v) for k, v in (await request.form()).items()})
    s = c.settings
    if not s.lti_issuer or params.get("iss") != s.lti_issuer:
        raise HTTPException(400, "unknown issuer")
    if params.get("client_id") and params["client_id"] != s.lti_client_id:
        raise HTTPException(400, "unknown client_id")
    state, nonce = _lti(request).new()
    query = {
        "scope": "openid", "response_type": "id_token", "response_mode": "form_post", "prompt": "none",
        "client_id": s.lti_client_id, "redirect_uri": params.get("target_link_uri") or s.lti_redirect_uri,
        "login_hint": params.get("login_hint", ""), "state": state, "nonce": nonce,
    }
    if "lti_message_hint" in params:
        query["lti_message_hint"] = params["lti_message_hint"]
    return RedirectResponse(f"{s.lti_auth_login_url}?{urlencode(query)}", status_code=302)


def verify_id_token(request: Request, c: Context, id_token: str, nonce: str) -> dict:
    lti = _lti(request)
    if lti.jwk_client is None:
        if not c.settings.lti_jwks_url:
            raise HTTPException(500, "LTI not configured")
        lti.jwk_client = jwt.PyJWKClient(c.settings.lti_jwks_url)
    try:
        key = lti.jwk_client.get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=c.settings.lti_client_id,
                            issuer=c.settings.lti_issuer, options={"require": ["exp", "iat", "sub", "nonce"]})
    except jwt.PyJWTError as exc:
        raise HTTPException(401, f"invalid id_token: {exc}") from exc
    if claims["nonce"] != nonce or claims["nonce"] in lti.used_nonces:
        raise HTTPException(401, "nonce mismatch or replay")
    lti.used_nonces.add(claims["nonce"])
    if claims.get(LTI + "version") != "1.3.0":
        raise HTTPException(400, "unsupported LTI version")
    if claims.get(LTI + "message_type") != "LtiResourceLinkRequest":
        raise HTTPException(400, "unsupported message type")
    if not claims.get(LTI + "deployment_id"):
        raise HTTPException(400, "missing deployment_id")
    return claims


@router.post("/lti/launch")
def launch(request: Request, id_token: str = Form(...), state: str = Form(...), c: Context = CTX, session=DB):
    nonce = _lti(request).consume(state)
    claims = verify_id_token(request, c, id_token, nonce)
    course = (claims.get(LTI + "context") or {}).get("id") or "unknown-course"
    roles = claims.get(LTI + "roles", [])
    is_staff = any(r.endswith(("#" + s, "/" + s)) or r.endswith(s) for r in roles for s in STAFF_ROLES)
    user = pseudonymize(f"{claims['iss']}|{claims['sub']}", c.settings.pseudonym_key)
    if is_staff:
        token = issue_learner_token(c, user, course, roles=["staff"])
        target = f"/app/#/mentor?course={course}"
    else:
        lr = ensure_learner(session, c, user, course)
        if claims.get("given_name") and session.get(Learner, user).display_name is None:
            lr.display_name = claims.get("given_name")     # first name only, shown to the mentor
        token = issue_learner_token(c, user, course)
        target = f"/app/#/learner?course={course}"
    audit(session, "lti", "launch", user, staff=is_staff, course=course)
    # Token travels in the URL fragment, which browsers do not send to servers or log.
    html = f"""<!doctype html><meta charset="utf-8"><title>Grasp</title>
<script>location.replace({target!r} + "&token=" + {token!r});</script>"""
    return HTMLResponse(html)


class PlatformTokenRequest(BaseModel):
    platform: str          # the LMS's LTI issuer (e.g. Moodle's wwwroot)
    user_id: str           # the LMS's own user id; pseudonymised here, never stored
    course_id: str
    staff: bool = False


@router.post("/platform/session-token")
def platform_session_token(body: PlatformTokenRequest, c: Context = CTX, session=DB, actor: str = STAFF):
    """For LMS plugins that embed the SDK in their own pages: mint the session token the page uses
    to post its learner's events. The pseudonym matches what an LTI launch from the same platform
    produces, so both paths land on one learner record. Only the platform API token may call this."""
    if actor not in ("staff", "dev"):
        raise HTTPException(403, "platform token required")
    user = pseudonymize(f"{body.platform}|{body.user_id}", c.settings.pseudonym_key)
    if not body.staff:
        ensure_learner(session, c, user, body.course_id)
    token = issue_learner_token(c, user, body.course_id, roles=["staff"] if body.staff else None)
    return {"learner_id": user, "course_id": body.course_id, "token": token,
            "expires_in": 4 * 3600}
