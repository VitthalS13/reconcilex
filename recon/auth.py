"""Local account authentication and authorization for the single-workspace API."""
import contextvars
import hashlib
import hmac
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Boolean, Float, Integer, String, case, delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, mapped_column
from starlette.concurrency import run_in_threadpool

from .db import Base, engine, audit

MODE = os.getenv("RECON_AUTH_MODE", "required")
if MODE not in ("required", "disabled"):
    raise RuntimeError("RECON_AUTH_MODE must be required or disabled.")
COOKIE = "rx_session"
SESSION_SECONDS = 8 * 60 * 60
ITERATIONS = 600_000
ROLES = ("viewer", "analyst", "reviewer", "admin")
principal = contextvars.ContextVar("reconcilex_principal", default=None)
router = APIRouter(prefix="/api/auth", tags=["authentication"])

class User(Base):
    __tablename__ = "auth_users"
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class Session(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    expires: Mapped[float] = mapped_column(Float, index=True)

class Attempt(Base):
    __tablename__ = "auth_attempts"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)
    until: Mapped[float] = mapped_column(Float, index=True)

def username_value(value):
    value = (value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,63}", value):
        raise ValueError("Use 3–64 lowercase letters, digits, dots, underscores or hyphens.")
    return value

def password_hash(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise ValueError("Password must contain 12–128 characters.")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
    return "$".join(("pbkdf2_sha256", str(ITERATIONS), salt, digest.hex()))

def verify_password(password, encoded):
    try:
        alg, iterations, salt, expected = encoded.split("$")
        if alg != "pbkdf2_sha256" or int(iterations) != ITERATIONS:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError, AttributeError):
        return False

DUMMY_HASH = password_hash(secrets.token_urlsafe(32))

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def csrf_token(token):
    return hashlib.sha256(("reconcilex-csrf-v1:" + token).encode()).hexdigest()

def identity(claim=None, fallback="local operator"):
    user = principal.get()
    if user is None:
        return claim.strip() if claim else fallback
    if claim and claim.strip().casefold() != user["username"].casefold():
        raise HTTPException(403, "The actor must be the signed-in account.")
    return user["username"]

def session_user(token):
    if not token or len(token) > 128:
        return None
    with engine.connect() as c:
        row = c.execute(select(User.username, User.role).join(Session, Session.username == User.username)
            .where(Session.token_hash == token_hash(token), Session.expires > time.time(),
                   User.active.is_(True))).mappings().first()
    return dict(row) if row and row["role"] in ROLES else None

def same_origin(request):
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        return False
    if not origin:
        return True
    try:
        parsed = urlsplit(origin)
        return (parsed.scheme, parsed.netloc) == (request.url.scheme, request.url.netloc)
    except ValueError:
        return False

def allowed_roles(method, path):
    if method in ("GET", "HEAD"):
        return set(ROLES)
    if method != "POST":
        return set()
    if path in ("/api/inspect", "/api/batches", "/api/runs", "/api/settlement-links/validate", "/api/settlement-links/suggest", "/api/settlement-reviews"):
        return {"analyst", "admin"}
    if re.fullmatch(r"/api/runs/\d+/retry", path):
        return {"analyst", "admin"}
    if re.fullmatch(r"/api/cases/\d+/(start|propose|validate|assign)", path):
        return {"analyst", "admin"}
    if re.fullmatch(r"/api/settlement-reviews/\d+/decision", path):
        return {"reviewer", "admin"}
    if re.fullmatch(r"/api/cases/\d+/(approve|return|reopen|link)", path):
        return {"reviewer", "admin"}
    if re.fullmatch(r"/api/results/\d+/decision", path) or \
       re.fullmatch(r"/api/runs/\d+/auto-approval", path) or \
       re.fullmatch(r"/api/auto-approval-jobs/\d+/retry", path):
        return {"reviewer", "admin"}
    return set()

def secure_response(response, protected):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if protected:
        response.headers["Cache-Control"] = "no-store"
    return response

async def guard(request, call_next):
    path, method = request.url.path, request.method
    protected = path.startswith("/api/") and path != "/api/health"
    user = None
    if MODE == "required" and protected:
        if method not in ("GET", "HEAD", "OPTIONS") and not same_origin(request):
            return secure_response(JSONResponse({"detail":"Cross-origin request rejected."}, status_code=403), protected)
        if path != "/api/auth/login":
            token = request.cookies.get(COOKIE, "")
            user = await run_in_threadpool(session_user, token)
            if not user:
                return secure_response(JSONResponse({"detail":"Sign in required."}, status_code=401), protected)
            if method not in ("GET", "HEAD", "OPTIONS"):
                provided = request.headers.get("x-csrf-token", "")
                if not re.fullmatch(r"[0-9a-f]{64}", provided) or not hmac.compare_digest(provided, csrf_token(token)):
                    return secure_response(JSONResponse({"detail":"Invalid CSRF token."}, status_code=403), protected)
                if path != "/api/auth/logout" and user["role"] not in allowed_roles(method, path):
                    return secure_response(JSONResponse({"detail":"Your role cannot perform this action."}, status_code=403), protected)
    marker = principal.set(user)
    try:
        response = await call_next(request)
    finally:
        principal.reset(marker)
    return secure_response(response, protected)

def locked_attempt(c, key, now):
    table = Attempt.__table__
    dialect_insert = pg_insert if c.dialect.name == "postgresql" else sqlite_insert
    statement = dialect_insert(table).values(key=key, count=0, until=now+300)
    statement = statement.on_conflict_do_update(
        index_elements=["key"],
        set_={"count": case((table.c.until <= now, 0), else_=table.c.count),
              "until": case((table.c.until <= now, now+300), else_=table.c.until)})
    return c.execute(statement.returning(table.c.count)).scalar_one()

def cleanup_attempts(now):
    # Release cleanup locks before acquiring login locks in a separate transaction.
    with engine.begin() as c:
        expired = select(Attempt.key).where(Attempt.until <= now).order_by(
            Attempt.until, Attempt.key).limit(100).with_for_update(skip_locked=True)
        c.execute(delete(Attempt).where(Attempt.key.in_(expired)))

def login_check(username, password, address, previous_token):
    now = time.time()
    cleanup_attempts(now)
    ip_key = token_hash("ip:"+address)
    user_key = token_hash("user:"+username)
    with engine.begin() as c:
        ip_count = locked_attempt(c, ip_key, now)
        if ip_count >= 20:
            return None, True
        user_count = locked_attempt(c, user_key, now)
        if user_count >= 5:
            return None, True
        row = c.execute(select(User.__table__).where(User.username == username)).mappings().first()
        ok = verify_password(password, row["password_hash"] if row else DUMMY_HASH)
        if not ok or not row or not row["active"] or row["role"] not in ROLES:
            c.execute(update(Attempt).where(Attempt.key == ip_key).values(count=ip_count+1))
            c.execute(update(Attempt).where(Attempt.key == user_key).values(count=user_count+1))
            return None, False
        c.execute(delete(Attempt).where(Attempt.key == user_key))
        c.execute(delete(Session).where(Session.expires <= now))
        if previous_token:
            c.execute(delete(Session).where(Session.token_hash == token_hash(previous_token)))
        token = secrets.token_urlsafe(32)
        c.execute(insert(Session).values(token_hash=token_hash(token), username=username, expires=now+SESSION_SECONDS))
        audit(c, "auth_login", username, username, {})
        return (token, {"username":username, "role":row["role"]}), False

@router.post("/login")
async def login(request: Request):
    if MODE != "required":
        raise HTTPException(409, "Authentication is disabled in this development mode.")
    if request.headers.get("x-reconcilex-client") != "studio" or not same_origin(request):
        raise HTTPException(403, "Invalid login origin.")
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "JSON required.")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 4096:
            raise HTTPException(413, "Request too large.")
    import json
    try:
        body = json.loads(data)
        username = username_value(body.get("username"))
        password = body.get("password")
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(401, "Invalid username or password.")
    address = request.client.host if request.client else "unknown"
    result, limited = await run_in_threadpool(login_check, username, password, address,
                                               request.cookies.get(COOKIE, ""))
    if limited:
        raise HTTPException(429, "Too many sign-in attempts. Try again in five minutes.",
                            headers={"Retry-After":"300"})
    if not result:
        raise HTTPException(401, "Invalid username or password.")
    token, user = result
    response = JSONResponse({"mode":MODE, "user":user, "csrf":csrf_token(token)})
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
        secure=os.getenv("RECON_SECURE_COOKIE", "false").lower() == "true", samesite="strict", path="/")
    return response

@router.get("/session")
def get_session(request: Request):
    token = request.cookies.get(COOKIE, "")
    return {"mode":MODE, "user":principal.get(), "csrf":csrf_token(token) if principal.get() else None}

@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE, "")
    user = principal.get()
    if user:
        with engine.begin() as c:
            c.execute(delete(Session).where(Session.token_hash == token_hash(token)))
            audit(c, "auth_logout", user["username"], user["username"], {})
    response = JSONResponse({"status":"signed_out"})
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict",
        secure=os.getenv("RECON_SECURE_COOKIE", "false").lower() == "true")
    return response
