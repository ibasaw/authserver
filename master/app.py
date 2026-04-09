from fastapi import FastAPI, HTTPException, Depends, Header, Request
import uuid
from pydantic import BaseModel
import jwt, time, os
#import docker
#from datetime import datetime
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from models.User import User
import bcrypt
import json
from mongoengine import connect
#from datetime import timezone
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import aiofiles

app = FastAPI()
MONGO_CONN_STR = os.getenv("MONGO_CONN_STR", "mongodb://localhost:27017/sof2_master")
SECRET = os.getenv("JWT_SECRET", "SUPER_SECRET_KEY_32BYTES")
GAME_FILES_DIR = Path(os.getenv("GAME_FILES_DIR", "./game_files"))
GAME_FILES_DIR.mkdir(exist_ok=True)
# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Connect to MongoDB
connect(host=MONGO_CONN_STR)

# in-memory registry (id -> metadata)
servers = {}

# Docker client (uses /var/run/docker.sock by default)
#docker_client = docker.from_env()


# --- DTOs ---
class LoginUserRequest(BaseModel):
    username: str
    email: str
    password: str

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
@app.post("/api/registerUser")
def register_user(user: LoginUserRequest) -> JSONResponse:
    # Check existing by email or username
    try:
        existing_email = User.objects(email=user.email).first()
        if existing_email is not None:
            raise HTTPException(status_code=409, detail="Email exists")
        existing_username = User.objects(username=user.username).first()
        if existing_username is not None:
            raise HTTPException(status_code=409, detail="Username exists")

        password_hash = bcrypt.hashpw(
            user.password.encode("utf-8"), bcrypt.gensalt(rounds=12)
        ).decode("utf-8")

        new_user = User(
            username=user.username, email=user.email, password_hash=password_hash
        )
        new_user.save()

        return JSONResponse(
            content={"result": "ok", "userId": str(new_user.id)}, status_code=200
        )
    except Exception as e:
        print(e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/loginUser")
def login_user(user: LoginUserRequest) -> JSONResponse:
    db_user = User.objects(username=user.username).first()
    if db_user is None:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not bcrypt.checkpw(
        user.password.encode("utf-8"), db_user.password_hash.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid credentials")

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
def get_users() -> JSONResponse:
    all_users = User.objects().to_json()
    return JSONResponse(content={"users": json.loads(all_users)}, status_code=200)


# --- Game Launcher Routes ---

class GameVersion(BaseModel):
    version: str
    downloadUrl: str
    releaseNotes: str

class DownloadRequest(BaseModel):
    version: str
    installPath: str

class LaunchRequest(BaseModel):
    installPath: str


@app.get("/api/game/version")
def get_game_version() -> JSONResponse:
    """Returns current game version info with file details"""
    version = "1.0.0"
    game_file = GAME_FILES_DIR / f"RemakeSoF-{version}.zip"
    
    file_size = game_file.stat().st_size if game_file.exists() else 0
    file_exists = game_file.exists()
    
    return JSONResponse(
        content={
            "version": version,
            "downloadUrl": f"http://localhost:8000/api/game/download/{version}",
            "fileSize": file_size,
            "available": file_exists,
            "releaseNotes": "Initial Release - RemakeSoF Game",
        },
        status_code=200,
    )


@app.get("/api/game/download/{version}")
async def download_game(
    version: str, user_id: str = Depends(decode_token_get_userid)
):
    """
    Authenticates user and provides download.
    
    - Development: Direct file streaming (limited concurrency)
    - Production: Uses X-Accel-Redirect for Nginx (unlimited concurrency)
    """
    game_file = GAME_FILES_DIR / f"RemakeSoF-{version}.zip"
    
    if not game_file.exists():
        raise HTTPException(
            status_code=404, 
            detail=f"Game version {version} not found on server"
        )
    
    # Production: Nginx X-Accel-Redirect (empfohlen!)
    # Nginx handhabt Download, FastAPI Worker bleibt frei
    use_nginx = os.getenv("USE_NGINX_ACCEL", "false").lower() == "true"
    
    if use_nginx:
        # Nginx internal redirect - extrem performant!
        return JSONResponse(
            content={},
            headers={
                "X-Accel-Redirect": f"/internal/game_files/RemakeSoF-{version}.zip",
                "Content-Type": "application/zip",
                "Content-Disposition": f"attachment; filename=RemakeSoF-{version}.zip"
            }
        )
    
    # Development: Direct streaming (begrenzte Kapazität)
    file_size = game_file.stat().st_size
    
    # Für kleine Dateien (<100MB) - direkte FileResponse
    if file_size < 100 * 1024 * 1024:
        return FileResponse(
            path=str(game_file),
            filename=f"RemakeSoF-{version}.zip",
            media_type="application/zip"
        )
    
    # Für große Dateien - Streaming mit Range Support
    async def file_iterator():
        async with aiofiles.open(game_file, mode="rb") as f:
            chunk_size = 1024 * 1024  # 1MB chunks
            while chunk := await f.read(chunk_size):
                yield chunk
    
    return StreamingResponse(
        file_iterator(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=RemakeSoF-{version}.zip",
            "Content-Length": str(file_size),
            "Accept-Ranges": "bytes"  # Resume-Support
        }
    )


@app.post("/api/game/launch")
def launch_game(
    request: LaunchRequest, user_id: str = Depends(decode_token_get_userid)
):
    """
    Handles game launch request.
    The launcher will start the game executable with the auth token.
    """
    return JSONResponse(
        content={
            "status": "success",
            "message": "Game launch authorized",
            "gameExecutable": "RemakeSoF.exe",
        },
        status_code=200,
    )


@app.post("/api/logoutUser")
def logout_user(user_id: str = Depends(decode_token_get_userid)):
    """Logout endpoint - invalidates session"""
    # TODO: Implement token blacklist if needed
    return JSONResponse(
        content={"status": "success", "message": "Logged out"}, status_code=200
    )


@app.post("/api/refreshUser")
def refresh_user_token(user_id: str = Depends(decode_token_get_userid)):
    """Refresh JWT token"""
    user = User.objects(id=user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Generate new token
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
