from fastapi import FastAPI, HTTPException, Depends, Header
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
skin_list = [
    "mullins_non_combat",
    "mullins_combat",
    "desert_soldier",
    "urban_soldier",
    "forest_soldier",
    "camo_soldier",
]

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


@app.post("/api/registerServer")
def register_server(
    entry: ServerEntry, user_id: str = Depends(decode_token_get_userid)
):
    """
    Startet einen Docker-Container für den Spielserver (aus Image 'sof2_server:latest')
    und registriert ihn. Returned container-id und bind-port.

    image_name = os.getenv("GAME_SERVER_IMAGE", "sof2_server:latest")

    # Container name (eindeutig machen)
    container_name = f"sof2_server_{entry.id}"

    # Wähle Host-Port (hier: nutze entry.port) — du kannst Port-Allocation automatisieren
    host_port = entry.port

    # setze interne Port, je nachdem, was dein server nutzt (z.B. 7777 UDP)
    internal_port = 7777

    # Ports mapping: Beispiel UDP. docker-py benötigt "ports" im Format {'7777/udp': host_port}
    ports = {f"{internal_port}/udp": host_port}

    # Umgebungsvariablen, Labels, Cmd overrides
    environment = {"MAP": entry.map, "OWNER": user_id, "SERVER_ID": entry.id}

    labels = {"managed_by": "sof2_master", "owner": user_id, "server_id": entry.id}

    try:
        # Optional: bestehende Container mit gleichem Namen entfernen
        try:
            existing = docker_client.containers.get(container_name)
            existing.remove(force=True)
        except docker.errors.NotFound:
            pass

        # Starte Container
        container = docker_client.containers.run(
            image=image_name,
            detach=True,
            name=container_name,
            ports=ports,
            environment=environment,
            labels=labels,
            # command: optional override, z. B. --map argument
            # command=["--map", entry.map]
        )

        # Registriere in-memory
        servers[entry.id] = {
            "id": entry.id,
            "owner": user_id,
            "container_id": container.id,
            "container_name": container_name,
            "host_port": host_port,
            "map": entry.map,
            "status": "starting",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        return JSONResponse(
            content={
                "result": "ok",
                "container_id": container.id,
                "host_port": host_port,
            },
            status_code=200,
        )
    except docker.errors.ImageNotFound:
        raise HTTPException(
            status_code=500, detail=f"Image {image_name} not found on host"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    """
    return JSONResponse(content={"result": "not_implemented"}, status_code=501)

@app.post("/api/stopServer")
def stop_server(server_id: str, user_id: str = Depends(decode_token_get_userid)):
    """
    meta = servers.get(server_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Server not registered")
    if meta["owner"] != user_id:
        raise HTTPException(status_code=403, detail="Not owner")

    try:
        cont = docker_client.containers.get(meta["container_name"])
        cont.remove(force=True)
    except docker.errors.NotFound:
        pass

    servers.pop(server_id, None)
    return JSONResponse(content={"result": "stopped"}, status_code=200)
    """
    return JSONResponse(content={"result": "not_implemented"}, status_code=501)


@app.get("/api/servers")
def get_servers():
    """
    # Optionally: refresh status from docker
    for sid, meta in list(servers.items()):
        try:
            cont = docker_client.containers.get(meta["container_name"])
            meta["status"] = cont.status
        except docker.errors.NotFound:
            meta["status"] = "not_found"
    return JSONResponse(content={"servers": list(servers.values())}, status_code=200)
    """
    return JSONResponse(content={"result": "not_implemented"}, status_code=501)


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
