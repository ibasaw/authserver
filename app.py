from __future__ import annotations

from typing import Any
from fastapi import FastAPI, HTTPException, Depends, Header, Request, Query
from fastapi.exceptions import RequestValidationError
import uuid
import hashlib
import shutil
import tarfile
import io
import logging
from pydantic import BaseModel, EmailStr, Field
import jwt, time, os
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
import json
from uuid import UUID

from authsvc.dependencies import get_user_repo
from authsvc.repositories.protocols import UserRepository
from authsvc.repositories.postgres.user_repository import DuplicateUserError
from authsvc.security import dummy_verify, hash_password, needs_rehash, verify_password
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import aiofiles

try:
    import zstandard as zstd  # type: ignore[import-unresolved]
except ImportError:
    zstd = None

logger = logging.getLogger("uvicorn.error")

app = FastAPI()
SECRET = os.getenv("JWT_SECRET", "SUPER_SECRET_KEY_32BYTES")
GAME_FILES_DIR = Path(os.getenv("GAME_FILES_DIR", "./game_files"))
GAME_FILES_DIR.mkdir(exist_ok=True)
UPLOAD_TEMP = Path(os.getenv("UPLOAD_TEMP_DIR", "./upload_temp"))
UPLOAD_TEMP.mkdir(exist_ok=True)


def _extract_archive(archive_path: Path, dest_dir: Path) -> None:
    """Entpackt ein Archiv (.tar.zst oder .zip) in dest_dir fuer Patch-Downloads."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = archive_path.name

    if name.endswith(".tar.zst"):
        if zstd is None:
            raise RuntimeError("zstandard nicht installiert — pip install zstandard")
        dctx = zstd.ZstdDecompressor()
        with open(archive_path, "rb") as fh:
            with dctx.stream_reader(fh) as reader:
                with tarfile.open(fileobj=reader, mode="r|") as tar:
                    tar.extractall(path=dest_dir, filter="data")
    elif name.endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archive_path) as zf:
            zf.extractall(dest_dir)
    else:
        raise ValueError(f"Unbekanntes Archivformat: {name}")
@app.exception_handler(RequestValidationError)
async def _flatten_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Turn FastAPI's nested 422 body into a single human-readable string.

    Default body: {"detail": [{"loc": [...], "msg": "...", "type": "..."}, ...]}
    Flat body:    {"detail": "Password: String should have at least 8 characters"}

    The game client only surfaces the status line + a single message, so the
    default shape is invisible to the player. We keep the first error (most
    forms only have one field wrong at a time) and prefix it with the field
    name so the player knows what to fix.
    """
    errors = exc.errors()
    if not errors:
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})
    first = errors[0]
    # loc looks like ("body", "password") or ("body", "user", "email") — pick
    # the last non-"body" segment as the field name.
    loc = [str(p) for p in first.get("loc", ()) if p != "body"]
    field = loc[-1] if loc else "request"
    msg = first.get("msg", "invalid value")
    return JSONResponse(
        status_code=422,
        content={"detail": f"{field.capitalize()}: {msg}"},
    )


# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# in-memory registry (id -> metadata)
servers = {}


# --- Auth policy (single source of truth) ---
# These constants drive both Pydantic validation on the register DTO AND the
# /api/auth/policy endpoint the Unity client fetches to render its UI hints.
# Bump these in one place and both server enforcement and client hint stay
# in sync — no drift between "what the form says" and "what the server allows".
USERNAME_MIN: int = 3
USERNAME_MAX: int = 50
PASSWORD_MIN: int = 8
PASSWORD_MAX: int = 1024


# --- DTOs ---
class RegisterUserRequest(BaseModel):
    username: str = Field(min_length=USERNAME_MIN, max_length=USERNAME_MAX)
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)


class LoginUserRequest(BaseModel):
    # No length constraints on login: the password is verified against an
    # existing hash; rejecting "too short" passwords here would just leak
    # which accounts predate a policy change and produce a 422 where the
    # natural answer is 401.
    #
    # Email is not part of the login schema (lookup is by username). The
    # launcher's JsonUtility serializes its login struct with an empty
    # "email": "" field; Pydantic's default extras policy is "ignore", so
    # the empty field is silently dropped rather than failing EmailStr
    # validation with a 422.
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=1024)


class LoginUserResponse(BaseModel):
    playerId: str
    username: str
    selectedSkinName: str
    token: str
    message: str


class ServerEntry(BaseModel):
    id: str
    ip: str
    port: int
    map: str


# --- Endpoints ---
@app.get("/api/auth/policy")
def get_auth_policy() -> JSONResponse:
    """Public account-creation policy for clients to render UI hints.

    The Unity register form fetches this once and shows the rules under each
    input ("at least 8 characters", etc.). Keeps the form's hint text and the
    server's enforcement in lockstep — bump a constant in app.py and both
    move together. No auth required; this exposes nothing sensitive.
    """
    return JSONResponse(
        content={
            "username": {"min_length": USERNAME_MIN, "max_length": USERNAME_MAX},
            "password": {"min_length": PASSWORD_MIN, "max_length": PASSWORD_MAX},
            "email": {"format": "rfc-5322"},
        },
        status_code=200,
    )


@app.post("/api/registerUser")
def register_user(
    user: RegisterUserRequest,
    repo: UserRepository = Depends(get_user_repo),
) -> JSONResponse:
    if repo.get_by_email(user.email) is not None:
        raise HTTPException(status_code=409, detail="Email exists")
    if repo.get_by_username(user.username) is not None:
        raise HTTPException(status_code=409, detail="Username exists")

    try:
        created = repo.create(
            username=user.username,
            email=user.email,
            password_hash=hash_password(user.password),
        )
    except DuplicateUserError:
        # Lost the race against a concurrent registration with the same
        # username/email — the pre-checks above missed it.
        raise HTTPException(status_code=409, detail="Username or email exists")
    return JSONResponse(
        content={"result": "ok", "userId": str(created.id)}, status_code=200
    )


@app.post("/api/loginUser")
def login_user(
    user: LoginUserRequest,
    repo: UserRepository = Depends(get_user_repo),
) -> JSONResponse:
    db_user = repo.get_by_username(user.username)
    if db_user is None:
        # Spend argon2 CPU anyway so unknown-username and wrong-password
        # responses take the same time. Closes a username-enumeration
        # timing side-channel.
        dummy_verify()
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_password(user.password, db_user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Transparent rehash: if the stored hash uses older argon2 parameters
    # than the current CryptContext, re-hash the plaintext we already have
    # in memory and persist before touching last_login. Player sees nothing.
    if needs_rehash(db_user.password_hash):
        repo.update_password_hash(db_user.id, hash_password(user.password))

    repo.touch_last_login(db_user.id)

    token: str = jwt.encode(
        {"sub": str(db_user.id), "exp": time.time() + 900}, SECRET, algorithm="HS256"
    )

    response_data = LoginUserResponse(
        playerId=str(db_user.id),
        username=db_user.username,
        selectedSkinName=db_user.selected_skin,
        token=token,
        message="Login successful",
    )
    return JSONResponse(content=response_data.model_dump(), status_code=200)


def decode_token_get_userid(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
        return payload["sub"]
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

# --- Server Browser DTOs ---
class RegisterServerRequest(BaseModel):
    hostname: str
    ip: str = ""
    port: int
    mapName: str = ""
    gametype: str = ""
    hasPassword: bool = False
    currentPlayers: int = 0
    maxPlayers: int
    description: str = ""
    password: str = ""
    rconPassword: str = ""
    version: str = ""


# --- Server Browser Endpoints (kein JWT - Dedicated Server hat keinen Login) ---

@app.post("/api/registerServer")
def register_server(server: RegisterServerRequest, request: Request):
    server_id = str(uuid.uuid4())
    rcon = server.rconPassword if server.rconPassword else str(uuid.uuid4())

    servers[server_id] = {
        "id": server_id,
        "hostname": server.hostname,
        "description": server.description,
        "ip": server.ip or request.client.host,  # type: ignore
        "port": server.port,
        "mapName": server.mapName,
        "gametype": server.gametype,
        "currentPlayers": server.currentPlayers,
        "maxPlayers": server.maxPlayers,
        "hasPassword": server.hasPassword,
        "password": server.password,
        "rconPassword": rcon,
        "ping": 0,
        "version": server.version,
    }

    return JSONResponse(
        content={"serverId": server_id, "message": "Server registered", "rconPassword": rcon},
        status_code=200,
    )

@app.put("/api/heartbeat/{server_id}")
def heartbeat(server_id: str, server: RegisterServerRequest):
    if server_id not in servers:
        raise HTTPException(status_code=404, detail="Server not found")

    entry = servers[server_id]
    entry["currentPlayers"] = server.currentPlayers
    entry["mapName"] = server.mapName
    entry["hasPassword"] = server.hasPassword

    return JSONResponse(
        content={"message": "Heartbeat received"}, status_code=200
    )


@app.delete("/api/removeServer/{server_id}")
def remove_server(server_id: str):
    if server_id not in servers:
        raise HTTPException(status_code=404, detail="Server not found")

    del servers[server_id]
    return JSONResponse(
        content={"message": "Server removed"}, status_code=200
    )

@app.get("/api/servers")
def get_servers(offset: int = 0, limit: int = 10):
    pass

    # Echte Server oder Mock-Fallback
    if servers:
        all_servers = list(servers.values())
    else:
        all_servers = _generate_mock_servers()

    total = len(all_servers)
    page = all_servers[offset:offset + limit]
    has_more = (offset + limit) < total

    return JSONResponse(
        content={
            "servers": page,
            "total": total,
            "offset": offset,
            "hasMore": has_more
        },
        status_code=200
    )


def _generate_mock_servers(): # type: ignore
    import random
    random.seed(42)

    map_names = ["mp_col1", "mp_frostbite", "mp_compound", "mp_shop", "mp_kam3", "mp_raven", "mp_hk", "mp_pra2", "mp_jor3", "mp_col2"]
    game_types = ["DM", "TDM", "CTF", "INF", "ELIM", "DEM"]
    prefixes = ["^1[EU]", "^4[US]", "^1[RU]", "^3[DE]", "^7[UK]", "^4[FR]", "^2[PL]", "^5[CZ]", "^6[NL]", "^2[BR]"]
    names = ["^3FragFest", "^1Warzone", "^4NightOps", "^6Elite", "^5Tactical", "^1Killbox", "^2Recon", "^3LONG LONG LONG SKFIEWFWO FKOWEKFWEKFOWEF", "^7Bravo", "^3Delta", "\x04^2SoF2Classic", "\x0B^5OldSchool", "^6ProMode", "^7Casual", "\x01^1Ranked", "^3Training"]

    mock_servers = []

    # bigchars-Showcase (16 Zeilen)
    for row in range(16):
        chars = "".join(chr(row * 16 + col) for col in range(16) if row * 16 + col != 0)
        mock_servers.append({
            "id": f"symbol-{row}",
            "hostname": f"{chars} ^7 bigchars Row {row} ({row*16}-{row*16+15})",
            "ip": f"10.0.0.{row + 1}",
            "port": 7777,
            "mapName": map_names[row % len(map_names)],
            "gametype": game_types[row % len(game_types)],
            "currentPlayers": 0,
            "maxPlayers": 16,
            "ping": 1,
            "hasPassword": False,
            "version": "1.0.0"
        })

    # 500 zufällige Mock-Server
    for i in range(500):
        max_pl = random.choice([8, 12, 16])
        mock_servers.append({
            "id": f"mock-{i}",
            "hostname": f"{random.choice(prefixes)} {random.choice(names)} ^7#{i+1}",
            "ip": f"192.168.{random.randint(1,254)}.{random.randint(1,254)}",
            "port": 7777 + random.randint(0, 99),
            "mapName": random.choice(map_names),
            "gametype": random.choice(game_types),
            "currentPlayers": random.randint(0, max_pl),
            "maxPlayers": max_pl,
            "ping": random.randint(5, 499),
            "hasPassword": random.random() < 0.2,
            "version": "1.0.0"
        })

    return mock_servers

@app.get("/api/users")
def get_users(
    offset: int = 0,
    limit: int = 50,
    repo: UserRepository = Depends(get_user_repo),
) -> JSONResponse:
    rows = repo.list_all(offset=offset, limit=limit)
    return JSONResponse(
        content={"users": [r.model_dump(mode="json") for r in rows]}, status_code=200
    )


# --- Game Launcher Routes ---

# Erlaubte Build-Typen fuer Download-Endpoints
ALLOWED_BUILD_TYPES = {"client", "assets", "server"}


def _parse_semver(v: str) -> tuple[int, ...]:
    """Parst '1.0.10' -> (1, 0, 10) fuer korrekte numerische Sortierung."""
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


def _get_latest_version(build_type: str) -> str | None:
    """Findet die neueste Version fuer einen Build-Typ (semantisch)."""
    type_dir = GAME_FILES_DIR / build_type
    if not type_dir.is_dir():
        return None
    versions = sorted(
        (d.name for d in type_dir.iterdir() if d.is_dir()),
        key=_parse_semver,
        reverse=True,
    )
    return versions[0] if versions else None


def _get_package_info(build_type: str, version: str) -> dict[str, Any] | None:
    """Gibt Paket-Infos zurueck (Archiv-Datei, Groesse, Manifest)."""
    version_dir = GAME_FILES_DIR / build_type / version
    if not version_dir.is_dir():
        return None

    # Archiv finden (tar.zst bevorzugt, dann zip)
    archive_file = None
    for pattern in ("*.tar.zst", "*.zip"):
        candidates = list(version_dir.glob(pattern))
        if candidates:
            archive_file = candidates[0]
            break

    # Manifest finden
    manifest_file = None
    for candidate in version_dir.glob("manifest-*.json"):
        manifest_file = candidate
        break

    if archive_file is None:
        return None

    return {
        "build_type": build_type,
        "version": version,
        "filename": archive_file.name,
        "size": archive_file.stat().st_size,
        "has_manifest": manifest_file is not None,
        "archive_path": archive_file,
        "manifest_path": manifest_file,
    }


@app.get("/api/game/version")
def get_game_version(target: str = Query(default="client")) -> JSONResponse:
    """Gibt die aktuelle Version und verfuegbare Pakete zurueck.

    target=client -> client + assets
    target=server -> server
    target=all -> client + assets und server separat
    """
    target = target.lower().strip()
    if target not in {"client", "server", "all"}:
        raise HTTPException(status_code=400, detail=f"Invalid target: {target}")

    def _build_payload(target_build_types: tuple[str, ...]) -> dict[str, Any]:
        latest_versions = [
            _get_latest_version(build_type)
            for build_type in target_build_types
        ]
        version = next((v for v in latest_versions if v is not None), None) or "0.0.0"

        packages: list[dict[str, Any]] = []
        for build_type in target_build_types:
            info = _get_package_info(build_type, version)
            if info is not None:
                packages.append({
                    "build_type": info["build_type"],
                    "version": info["version"],
                    "filename": info["filename"],
                    "size": info["size"],
                    "downloadUrl": f"/api/game/download/{info['build_type']}/{info['version']}",
                    "manifestUrl": f"/api/game/manifest/{info['build_type']}/{info['version']}",
                })

        return {
            "version": version,
            "available": len(packages) > 0,
            "packages": packages,
        }

    if target == "client":
        return JSONResponse(content=_build_payload(("client", "assets")), status_code=200)

    if target == "server":
        return JSONResponse(content=_build_payload(("server",)), status_code=200)

    client_payload = _build_payload(("client", "assets"))
    server_payload = _build_payload(("server",))
    return JSONResponse(
        content={
            "client": client_payload,
            "server": server_payload,
        },
        status_code=200,
    )


@app.get("/api/game/manifest/{build_type}/{version}")
def get_game_manifest(build_type: str, version: str) -> JSONResponse:
    """Gibt das Manifest (SHA256-Hashes aller Dateien) zurueck.

    Der Launcher kann damit pruefen welche Dateien sich geaendert haben
    und nur geaenderte Dateien neu herunterladen.
    """
    if build_type not in ALLOWED_BUILD_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid build_type: {build_type}")

    info = _get_package_info(build_type, version)
    if info is None or info["manifest_path"] is None:
        raise HTTPException(status_code=404, detail="Manifest not found")

    manifest = json.loads(info["manifest_path"].read_text(encoding="utf-8"))
    return JSONResponse(content=manifest)


@app.get("/api/game/download/{build_type}/{version}")
async def download_game(
    build_type: str,
    version: str,
    user_id: str = Depends(decode_token_get_userid),
):
    """Streamt ein Archiv an den authentifizierten User.

    - Development: Direct file streaming
    - Production: Nginx X-Accel-Redirect
    """
    if build_type not in ALLOWED_BUILD_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid build_type: {build_type}")

    info = _get_package_info(build_type, version)
    if info is None:
        raise HTTPException(
            status_code=404,
            detail=f"{build_type} {version} not found",
        )

    archive_path: Path = info["archive_path"]
    filename: str = info["filename"]
    file_size: int = info["size"]

    # Content-Type nach Dateiendung
    if filename.endswith(".tar.zst"):
        media_type = "application/zstd"
    else:
        media_type = "application/zip"

    # Production: Nginx X-Accel-Redirect
    use_nginx = os.getenv("USE_NGINX_ACCEL", "false").lower() == "true"
    if use_nginx:
        return JSONResponse(
            content={},
            headers={
                "X-Accel-Redirect": f"/internal/game_files/{build_type}/{version}/{filename}",
                "Content-Type": media_type,
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    # Development: Direct streaming
    if file_size < 100 * 1024 * 1024:
        return FileResponse(
            path=str(archive_path),
            filename=filename,
            media_type=media_type,
        )

    async def file_iterator():
        async with aiofiles.open(archive_path, mode="rb") as f:
            chunk_size = 1024 * 1024  # 1 MB
            while chunk := await f.read(chunk_size):
                yield chunk

    return StreamingResponse(
        file_iterator(),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(file_size),
        },
    )


class PatchRequest(BaseModel):
    files: list[str]


@app.post("/api/game/patch/{build_type}/{version}")
async def create_patch(
    build_type: str,
    version: str,
    body: PatchRequest,
    user_id: str = Depends(decode_token_get_userid),
):
    """Erstellt ein Tar-Archiv mit nur den angeforderten Dateien.

    Liest direkt aus dem .tar.zst Vollarchiv — kein Entpacken auf Disk noetig.
    Der Launcher schickt eine Liste von Dateipfaden die fehlen oder korrupt sind.
    Der Server liefert ein tar-Archiv mit genau diesen Dateien zurueck.
    """
    if build_type not in ALLOWED_BUILD_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid build_type: {build_type}")

    info = _get_package_info(build_type, version)
    if info is None:
        raise HTTPException(
            status_code=404,
            detail=f"No archive found for {build_type}/{version}",
        )

    archive_path: Path = info["archive_path"]

    # Gewuenschte Pfade normalisieren und validieren
    requested: set[str] = set()
    for rel_path in body.files:
        normalized = rel_path.replace("\\", "/")
        if ".." in normalized or normalized.startswith("/"):
            continue
        requested.add(normalized)

    if not requested:
        raise HTTPException(status_code=400, detail="No valid file paths provided")

    # Archiv oeffnen und gewuenschte Dateien in ein neues tar packen
    buffer = io.BytesIO()
    found_count = 0

    if str(archive_path).endswith(".tar.zst"):
        if zstd is None:
            raise HTTPException(status_code=500, detail="zstandard not installed on server")
        dctx = zstd.ZstdDecompressor()
        with open(archive_path, "rb") as fh:
            with dctx.stream_reader(fh) as reader:
                with tarfile.open(fileobj=reader, mode="r|") as src_tar:
                    with tarfile.open(fileobj=buffer, mode="w") as dst_tar:
                        for member in src_tar:
                            name = member.name.replace("\\", "/")
                            if name in requested:
                                fileobj = src_tar.extractfile(member)
                                if fileobj is not None:
                                    dst_tar.addfile(member, fileobj)
                                    found_count += 1
                                    if found_count >= len(requested):
                                        break
    elif str(archive_path).endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archive_path) as zf:
            with tarfile.open(fileobj=buffer, mode="w") as dst_tar:
                for zip_info in zf.infolist():
                    name = zip_info.filename.replace("\\", "/")
                    if name in requested:
                        data = zf.read(zip_info.filename)
                        ti = tarfile.TarInfo(name=name)
                        ti.size = len(data)
                        dst_tar.addfile(ti, io.BytesIO(data))
                        found_count += 1
    else:
        raise HTTPException(status_code=500, detail=f"Unsupported archive format: {archive_path.name}")

    if found_count == 0:
        raise HTTPException(status_code=404, detail="None of the requested files found in archive")

    patch_bytes = buffer.getvalue()

    return StreamingResponse(
        io.BytesIO(patch_bytes),
        media_type="application/x-tar",
        headers={
            "Content-Length": str(len(patch_bytes)),
            "Content-Disposition": f'attachment; filename="patch-{build_type}-{version}.tar"',
            "X-Patch-File-Count": str(found_count),
            "X-Patch-Requested-Count": str(len(requested)),
        },
    )


# --- Chunked Upload (distribute.py → AuthServer) ---

class InitUploadRequest(BaseModel):
    version: str
    build_type: str
    filename: str
    total_size: int
    sha256: str


@app.post("/api/game/upload/init")
async def init_upload(
    body: InitUploadRequest,
    user_id: str = Depends(decode_token_get_userid),
):
    """Initialisiert einen Chunked Upload. Gibt upload_id und chunk_size zurueck."""
    upload_id = str(uuid.uuid4())
    upload_dir = UPLOAD_TEMP / upload_id
    upload_dir.mkdir(parents=True)

    meta = {
        "version": body.version,
        "build_type": body.build_type,
        "filename": body.filename,
        "total_size": body.total_size,
        "sha256": body.sha256,
        "user_id": user_id,
        "received": 0,
        "chunks": 0,
    }
    (upload_dir / "meta.json").write_text(json.dumps(meta))

    return JSONResponse(content={
        "upload_id": upload_id,
        "chunk_size": 5 * 1024 * 1024,  # 5 MB
    })


@app.put("/api/game/upload/{upload_id}/chunk/{chunk_index}")
async def upload_chunk(
    upload_id: str,
    chunk_index: int,
    request: Request,
    user_id: str = Depends(decode_token_get_userid),
):
    """Empfaengt einen einzelnen Chunk per Raw-Body-Streaming."""
    upload_dir = UPLOAD_TEMP / upload_id
    if not upload_dir.exists():
        raise HTTPException(status_code=404, detail="Upload not found")

    # Chunk streamen
    chunk_path = upload_dir / f"chunk_{chunk_index:06d}"
    size = 0
    async with aiofiles.open(chunk_path, "wb") as f:
        async for data in request.stream():
            await f.write(data)
            size += len(data)

    # Meta updaten
    meta_path = upload_dir / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["received"] += size
    meta["chunks"] = max(meta["chunks"], chunk_index + 1)
    meta_path.write_text(json.dumps(meta))

    return JSONResponse(content={
        "chunk_index": chunk_index,
        "size": size,
        "progress": meta["received"] / meta["total_size"],
    })


@app.post("/api/game/upload/{upload_id}/finalize")
async def finalize_upload(
    upload_id: str,
    request: Request,
    user_id: str = Depends(decode_token_get_userid),
):
    """Fuegt Chunks zusammen, verifiziert SHA256, speichert Archiv + Manifest."""
    upload_dir = UPLOAD_TEMP / upload_id
    if not upload_dir.exists():
        raise HTTPException(status_code=404, detail="Upload not found")

    meta = json.loads((upload_dir / "meta.json").read_text())

    # Manifest aus Request-Body lesen
    body = await request.json()
    manifest = body.get("manifest", {})

    # Zielordner: game_files/{build_type}/{version}/
    dest_dir = GAME_FILES_DIR / meta["build_type"] / meta["version"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / meta["filename"]

    # Chunks zusammenfuehren + SHA256 berechnen
    h = hashlib.sha256()
    chunk_files = sorted(upload_dir.glob("chunk_*"))
    async with aiofiles.open(dest_path, "wb") as out:
        for chunk_path in chunk_files:
            data = chunk_path.read_bytes()
            h.update(data)
            await out.write(data)

    # SHA256 verifizieren
    computed_hash = h.hexdigest()
    if computed_hash != meta["sha256"]:
        dest_path.unlink(missing_ok=True)
        shutil.rmtree(upload_dir, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail=f"SHA256 mismatch: expected {meta['sha256'][:16]}..., got {computed_hash[:16]}..."
        )

    # Manifest speichern
    manifest_path = dest_dir / f"manifest-{meta['build_type']}-{meta['version']}.json"
    async with aiofiles.open(manifest_path, "w") as f:
        await f.write(json.dumps(manifest, indent=2))

    # Hinweis: Patch-Downloads lesen direkt aus dem Archiv,
    # kein Entpacken auf Disk noetig.

    # Temp aufraeumen
    shutil.rmtree(upload_dir, ignore_errors=True)

    return JSONResponse(content={
        "status": "ok",
        "filename": meta["filename"],
        "build_type": meta["build_type"],
        "version": meta["version"],
        "size": dest_path.stat().st_size,
        "sha256": computed_hash,
    })


@app.get("/api/game/upload/{upload_id}/status")
async def upload_status(
    upload_id: str,
    user_id: str = Depends(decode_token_get_userid),
):
    """Gibt den aktuellen Upload-Fortschritt zurueck (fuer Resume)."""
    upload_dir = UPLOAD_TEMP / upload_id
    if not upload_dir.exists():
        raise HTTPException(status_code=404, detail="Upload not found")

    meta = json.loads((upload_dir / "meta.json").read_text())
    return JSONResponse(content={
        "upload_id": upload_id,
        "received": meta["received"],
        "total_size": meta["total_size"],
        "progress": meta["received"] / meta["total_size"],
        "chunks": meta["chunks"],
    })


@app.post("/api/logoutUser")
def logout_user(user_id: str = Depends(decode_token_get_userid)):
    """Logout endpoint - invalidates session"""
    # TODO: Implement token blacklist if needed
    return JSONResponse(
        content={"status": "success", "message": "Logged out"}, status_code=200
    )


@app.post("/api/refreshUser")
def refresh_user_token(
    user_id: str = Depends(decode_token_get_userid),
    repo: UserRepository = Depends(get_user_repo),
):
    """Refresh JWT token"""
    try:
        user_uuid = UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid token subject")

    user = repo.get_by_id(user_uuid)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    token = jwt.encode(
        {"sub": str(user.id), "exp": time.time() + 900}, SECRET, algorithm="HS256"
    )

    return JSONResponse(
        content={
            "playerId": str(user.id),
            "username": user.username,
            "selectedSkinName": user.selected_skin,
            "token": token,
            "message": "Token refreshed",
        },
        status_code=200,
    )
