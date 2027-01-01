"""Rusi Ragasiyam Home Bakes & Classes - back end.

FastAPI + MongoDB Atlas. Stores everything the admin edits (texts, cakes,
classes, menu, gallery, reviews, uploaded photos) so that changes are visible
to every visitor. The website itself lives in the separate rusi_Web repository.

Run locally (from this folder):
    .venv\\Scripts\\python -m uvicorn app:app --port 8000
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

from bson import Binary, ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pymongo import MongoClient
from pymongo.errors import PyMongoError

API_DIR = Path(__file__).resolve().parent
load_dotenv(API_DIR / ".env")
# Optional: when the website folder sits next to this one (local development),
# it is served from here too, so one address shows both the page and the API.
SITE_DIR = Path(os.environ.get("SITE_DIR", "") or API_DIR.parent / "rusi_Web")


# --------------------------------------------------------------------------
# Configuration (all secrets come from .env or the host's env vars)
# --------------------------------------------------------------------------
def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing setting {name}. Copy .env.example to .env and fill it in.")
    return value


def _mongo_uri() -> str:
    """Use MONGODB_URI as-is, or build it from user / password / host."""
    uri = os.environ.get("MONGODB_URI", "").strip()
    if uri:
        return uri
    user = quote_plus(_required("MONGODB_USER"))
    password = quote_plus(_required("MONGODB_PASSWORD"))
    host = _required("MONGODB_HOST")
    return f"mongodb+srv://{user}:{password}@{host}/?retryWrites=true&w=majority"


ADMIN_USERNAME = _required("ADMIN_USERNAME")
ADMIN_PASSWORD_HASH = _required("ADMIN_PASSWORD_HASH")  # made by set_admin_password.py
SECRET_KEY = _required("SECRET_KEY").encode()
DB_NAME = os.environ.get("MONGODB_DB", "rusi_ragasiyam")
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]

TOKEN_HOURS = 12
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_SITE_BYTES = 1024 * 1024
IMAGE_SIGNATURES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),
}

client = MongoClient(_mongo_uri(), serverSelectionTimeoutMS=8000, appname="rusi-ragasiyam-site")
db = client[DB_NAME]
site_col = db["site"]
images_col = db["images"]

app = FastAPI(title="Rusi Ragasiyam Home Bakes API", docs_url=None, redoc_url=None, openapi_url=None)

if ALLOWED_ORIGINS:  # only needed when the page is hosted on a different domain than this API
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )


log = logging.getLogger("uvicorn.error")


@app.exception_handler(PyMongoError)
def _database_down(_: Request, error: PyMongoError) -> JSONResponse:
    # The reason goes to the server log only (never to visitors).
    log.error("Database error: %s: %s", type(error).__name__, str(error)[:300])
    return JSONResponse({"detail": "The database is not reachable right now. Please try again."}, status_code=503)


# --------------------------------------------------------------------------
# Admin password and login tokens
# --------------------------------------------------------------------------
def hash_password(password: str, salt: bytes | None = None, rounds: int = 600_000) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt_hex, digest_hex = stored.split("$")
        expected = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(expected.hex(), digest_hex)


def _sign(payload: str) -> str:
    return hmac.new(SECRET_KEY, payload.encode(), hashlib.sha256).hexdigest()


def make_token() -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) + TOKEN_HOURS * 3600}).encode()).decode()
    return f"{payload}.{_sign(payload)}"


def require_admin(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    payload, _, signature = token.partition(".")
    valid = bool(payload) and hmac.compare_digest(_sign(payload), signature)
    if valid:
        try:
            valid = json.loads(base64.urlsafe_b64decode(payload))["exp"] > time.time()
        except (ValueError, KeyError, TypeError):
            valid = False
    if not valid:
        raise HTTPException(status_code=401, detail="Please log in again.")


# Slow down password guessing: 5 wrong attempts per address, then a 15 minute wait.
_failed_logins: dict[str, list[float]] = {}
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5


@app.post("/api/login")
async def login(request: Request) -> dict:
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    recent = [t for t in _failed_logins.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    if len(recent) >= LOGIN_MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Too many wrong attempts. Please wait 15 minutes and try again.")
    try:
        body = await request.json()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid request.")
    user_ok = hmac.compare_digest(username.encode(), ADMIN_USERNAME.encode())
    password_ok = verify_password(password, ADMIN_PASSWORD_HASH)
    if not (user_ok and password_ok):
        recent.append(now)
        _failed_logins[ip] = recent
        raise HTTPException(status_code=401, detail="Incorrect username or password.")
    _failed_logins.pop(ip, None)
    return {"token": make_token(), "expiresInHours": TOKEN_HOURS}


@app.get("/api/session", dependencies=[Depends(require_admin)])
def session() -> dict:
    return {"ok": True}


# --------------------------------------------------------------------------
# Site content
# --------------------------------------------------------------------------
TEXT_KEYS = ("heroTitle", "heroSubtitle", "aboutTitle", "aboutP1", "address", "phone")
PAGE_PHOTO_KEYS = ("heroImage", "aboutImage")  # main photos of the first page and the About section
LIST_SECTIONS = ("creations", "classes", "classSlides", "gallery", "reviews")
MAX_EXTRA_PHOTOS = 10
PHOTO_OK = re.compile(r"^(https?://|/api/images/[0-9a-f]{24}$|images/[\w.\-/]+$)", re.IGNORECASE)


def _clean_text(value: object, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _clean_photo(value: object) -> str:
    photo = _clean_text(value, 2000)
    if photo and not PHOTO_OK.match(photo):
        raise HTTPException(status_code=422, detail="Photo must be an uploaded image or a web link starting with http.")
    return photo


def _clean_items(items: object) -> list[dict]:
    if not isinstance(items, list) or len(items) > 300:
        raise HTTPException(status_code=422, detail="Invalid list of items.")
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="Invalid item.")
        extra = item.get("photos") or []
        if not isinstance(extra, list) or len(extra) > MAX_EXTRA_PHOTOS:
            raise HTTPException(status_code=422, detail=f"A card can have up to {MAX_EXTRA_PHOTOS} extra photos.")
        cleaned.append({
            "title": _clean_text(item.get("title"), 200),
            "badge": _clean_text(item.get("badge"), 100),
            "desc": _clean_text(item.get("desc"), 3000),
            "photo": _clean_photo(item.get("photo")),
            # More photos of the same item, shown as a slideshow on its card.
            "photos": [p for p in (_clean_photo(value) for value in extra) if p],
        })
    return cleaned


def clean_site_data(data: object) -> dict:
    """Keep only the fields the page uses, with sensible size limits."""
    if not isinstance(data, dict) or not isinstance(data.get("texts"), dict) or not isinstance(data.get("menu"), dict):
        raise HTTPException(status_code=422, detail="Invalid site data.")
    if len(data["menu"]) > 30:
        raise HTTPException(status_code=422, detail="Too many menu categories.")
    texts = {key: _clean_text(data["texts"].get(key), 3000) for key in TEXT_KEYS}
    for key in PAGE_PHOTO_KEYS:
        texts[key] = _clean_photo(data["texts"].get(key))
    cleaned = {
        "texts": texts,
        "menu": {_clean_text(cat, 100): _clean_items(items) for cat, items in data["menu"].items()},
    }
    for section in LIST_SECTIONS:
        cleaned[section] = _clean_items(data.get(section, []))
    return cleaned


def _delete_unused_images(data: dict) -> None:
    """Remove uploaded photos no longer used anywhere (older than an hour, so a fresh upload is safe)."""
    used = {ObjectId(i) for i in re.findall(r"/api/images/([0-9a-f]{24})", json.dumps(data))}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    images_col.delete_many({"_id": {"$nin": list(used)}, "created_at": {"$lt": cutoff}})


@app.get("/api/site")
def get_site(response: Response) -> dict:
    """Saved site content, or null when the admin has not changed anything yet."""
    response.headers["Cache-Control"] = "no-store"
    doc = site_col.find_one({"_id": "main"})
    return {"data": doc["data"] if doc else None, "updatedAt": doc["updated_at"].isoformat() if doc else None}


@app.put("/api/site", dependencies=[Depends(require_admin)])
async def save_site(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > MAX_SITE_BYTES:
        raise HTTPException(status_code=413, detail="Too much content to save at once.")
    try:
        data = clean_site_data(json.loads(raw))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid request.")
    now = datetime.now(timezone.utc)
    site_col.update_one({"_id": "main"}, {"$set": {"data": data, "updated_at": now}}, upsert=True)
    _delete_unused_images(data)
    return {"ok": True, "updatedAt": now.isoformat()}


@app.delete("/api/site", dependencies=[Depends(require_admin)])
def reset_site() -> dict:
    """Forget all admin edits; the page goes back to its built-in content."""
    site_col.delete_one({"_id": "main"})
    images_col.delete_many({})
    return {"ok": True}


# --------------------------------------------------------------------------
# Uploaded photos (stored in MongoDB)
# --------------------------------------------------------------------------
@app.post("/api/images", dependencies=[Depends(require_admin)])
async def upload_image(request: Request) -> dict:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    signatures = IMAGE_SIGNATURES.get(content_type)
    if not signatures:
        raise HTTPException(status_code=415, detail="Please upload a JPG, PNG, WebP or GIF photo.")
    data = await request.body()
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Photo is larger than 5 MB. Please choose a smaller one.")
    if not data.startswith(signatures):
        raise HTTPException(status_code=415, detail="That file does not look like a valid photo.")
    result = images_col.insert_one({
        "content_type": content_type,
        "data": Binary(data),
        "created_at": datetime.now(timezone.utc),
    })
    return {"url": f"/api/images/{result.inserted_id}"}


@app.get("/api/images/{image_id}")
def get_image(image_id: str) -> Response:
    try:
        doc = images_col.find_one({"_id": ObjectId(image_id)})
    except InvalidId:
        doc = None
    if not doc:
        raise HTTPException(status_code=404, detail="Photo not found.")
    return Response(
        content=bytes(doc["data"]),
        media_type=doc["content_type"],
        headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/health")
def health() -> dict:
    client.admin.command("ping")
    return {"ok": True, "database": DB_NAME}


# --------------------------------------------------------------------------
# The website, only when its folder is present (local development)
# --------------------------------------------------------------------------
if (SITE_DIR / "index.html").is_file():

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(SITE_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/config.js", include_in_schema=False)
    def site_config() -> FileResponse:
        return FileResponse(SITE_DIR / "config.js", headers={"Cache-Control": "no-cache"})

    app.mount("/images", StaticFiles(directory=SITE_DIR / "images"), name="images")

else:

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {"service": "Rusi Ragasiyam Home Bakes API", "health": "/api/health"}
