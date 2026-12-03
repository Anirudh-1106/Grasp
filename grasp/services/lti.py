"""LTI 1.3 tool endpoints: OIDC third-party login, resource-link launch, and the tool's JWKS.

Flow: platform -> /lti/login (iss, login_hint, ...) -> redirect to the platform's auth endpoint
with state + nonce -> platform POSTs id_token to /lti/launch -> we verify the JWT against the
platform's JWKS (issuer, audience, nonce, expiry, LTI claims), pseudonymise the user, and hand
the browser to the dashboard (staff) or the learner view with a short-lived session token.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from grasp.db import audit
from grasp.db.models import Learner, LTIKey, LTILaunchState
from grasp.privacy import pseudonymize
from grasp.services.context import CTX, DB, STAFF, Context, ensure_learner, issue_learner_token

router = APIRouter(tags=["lti"])

LTI = "https://purl.imsglobal.org/spec/lti/claim/"
STAFF_ROLES = ("Instructor", "TeachingAssistant", "ContentDeveloper", "Mentor", "Administrator")
_STATE_TTL_S = 600


class LTIState:
    """State/nonce store and signing key, both in the database so every replica agrees.

    A state is single-use: consuming it flips `used` in one conditional UPDATE, so two replicas
    racing on the same launch cannot both succeed. Nonces are unique, which blocks replays."""

    def __init__(self, SessionLocal, key_file: str = ""):
        self.SessionLocal = SessionLocal
        key = self._load_key(key_file)
        self.private_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption())
        self.public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {
            "kid": self.kid, "alg": "RS256", "use": "sig"}
        self.jwk_client = None   # set lazily from settings, or injected in tests

    def _load_key(self, key_file: str):
        if key_file:
            pem = Path(key_file).read_bytes()
            self.kid = hashlib.sha256(pem).hexdigest()[:16]
            return serialization.load_pem_private_key(pem, password=None)
        with self.SessionLocal() as db:
            row = db.execute(select(LTIKey).order_by(LTIKey.created_at, LTIKey.kid)).scalars().first()
            if row is None:
                key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
                pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()).decode()
                db.add(LTIKey(kid=secrets.token_hex(8), private_pem=pem))
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                # Another replica may have inserted first: everyone uses the oldest key.
                row = db.execute(select(LTIKey).order_by(LTIKey.created_at, LTIKey.kid)).scalars().first()
            self.kid = row.kid
            return serialization.load_pem_private_key(row.private_pem.encode(), password=None)

    def new(self) -> tuple[str, str]:
        now = datetime.now(timezone.utc)
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        with self.SessionLocal() as db:
            db.execute(delete(LTILaunchState).where(LTILaunchState.expires_at < now - timedelta(days=1)))
            db.add(LTILaunchState(state=state, nonce=nonce, expires_at=now + timedelta(seconds=_STATE_TTL_S)))
            db.commit()
        return state, nonce

    def consume(self, state: str) -> str:
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            claimed = db.execute(update(LTILaunchState)
                                 .where(LTILaunchState.state == state, LTILaunchState.used.is_(False),
                                        LTILaunchState.expires_at > now)
                                 .values(used=True)).rowcount
            db.commit()
            row = db.get(LTILaunchState, state) if claimed == 1 else None
            if row is None:
                raise HTTPException(400, "invalid or expired state")
            return row.nonce


def _lti(request: Request, c: Context) -> LTIState:
    if not hasattr(request.app.state, "lti"):
        request.app.state.lti = LTIState(c.SessionLocal, c.settings.lti_private_key_file)
    return request.app.state.lti


@router.get("/lti/jwks")
def jwks(request: Request, c: Context = CTX):
    return {"keys": [_lti(request, c).public_jwk]}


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
    state, nonce = _lti(request, c).new()
    query = {
        "scope": "openid", "response_type": "id_token", "response_mode": "form_post", "prompt": "none",
        "client_id": s.lti_client_id, "redirect_uri": params.get("target_link_uri") or s.lti_redirect_uri,
        "login_hint": params.get("login_hint", ""), "state": state, "nonce": nonce,
    }
    if "lti_message_hint" in params:
        query["lti_message_hint"] = params["lti_message_hint"]
    return RedirectResponse(f"{s.lti_auth_login_url}?{urlencode(query)}", status_code=302)


def verify_id_token(request: Request, c: Context, id_token: str, nonce: str) -> dict:
    lti = _lti(request, c)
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
    if claims["nonce"] != nonce:
        raise HTTPException(401, "nonce mismatch")
    if claims.get(LTI + "version") != "1.3.0":
        raise HTTPException(400, "unsupported LTI version")
    if claims.get(LTI + "message_type") != "LtiResourceLinkRequest":
        raise HTTPException(400, "unsupported message type")
    if not claims.get(LTI + "deployment_id"):
        raise HTTPException(400, "missing deployment_id")
    return claims


@router.post("/lti/launch")
def launch(request: Request, id_token: str = Form(...), state: str = Form(...), c: Context = CTX, session=DB):
    nonce = _lti(request, c).consume(state)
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
