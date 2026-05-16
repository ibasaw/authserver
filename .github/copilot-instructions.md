# GitHub Copilot Instructions für authserver

## Projekt-Übersicht

Dieses Projekt ist ein **FastAPI Backend** für den Game Launcher (https://github.com/anatoli308/gamelauncher).

**Technologie Stack:**
- FastAPI (Python 3.12)
- PostgreSQL 18 + SQLAlchemy 2.0 + Alembic (Authentifizierung & User Management)
- psycopg 3 (binary driver)
- passlib + argon2 (Password Hashing — argon2id only)
- Docker / Podman (Deployment)
- Nginx (Reverse Proxy für Downloads)

**Hauptverantwortungen:**
1. User Authentication (JWT Token)
2. Game Downloads (File Streaming)
3. Game Server Management (Docker)
4. Version Management

---

## Architektur

```
┌─────────────────────────────┐
│  Tauri App (gamelauncher)   │
│  (Rust/React/TypeScript)    │
└──────────────┬──────────────┘
               │ HTTP REST API
     ┌─────────▼──────────┐
     │  FastAPI Backend   │
     │  (this project)    │
     └────────────────────┘
```

**Wichtig:** Dieser Server ist **rein für API-Funktionalität**, nicht für Rendering oder UI.

---

## Code-Richtlinien

### 1. Endpoints Design

**Konvention:**
- Alle Endpoints starten mit `/api/`
- Gruppierung nach Feature: `/api/auth/`, `/api/game/`, `/api/servers/`, `/api/workshop/`, etc.
- Authentifizierung via JWT Bearer Token (Header: `Authorization: Bearer <token>`)

**Beispiel:**
```python
@app.get("/api/game/version")
def get_game_version() -> JSONResponse:
    """Returns current game version info"""
    pass

@app.post("/api/game/download/{version}")
async def download_game(
    version: str, 
    user_id: str = Depends(decode_token_get_userid)
) -> FileResponse:
    """Authenticated download endpoint"""
    pass
```

### 2. Response Format

**Standard JSON Response:**
```python
return JSONResponse(
    content={
        "status": "success",  # oder "error"
        "data": {...},        # optional
        "message": "...",     # optional
    },
    status_code=200
)
```

**Error Handling:**
```python
raise HTTPException(
    status_code=401,
    detail="Invalid credentials"
)
```

### 3. Authentication

**JWT Token Dependency:**
```python
def decode_token_get_userid(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
        return payload["sub"]  # user_id
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
```

**Alle User-bezogenen Endpoints müssen diese Dependency nutzen:**
```python
@app.post("/api/endpoint")
def my_endpoint(user_id: str = Depends(decode_token_get_userid)):
    # user_id ist jetzt verfügbar
    pass
```

### 4. Datei-Downloads

**Kleine Dateien (<100MB):**
```python
return FileResponse(
    path=str(game_file),
    filename="game.zip",
    media_type="application/zip"
)
```

**Große Dateien (>100MB):**
```python
async def file_iterator():
    async with aiofiles.open(game_file, mode="rb") as f:
        while chunk := await f.read(1024 * 1024):  # 1MB chunks
            yield chunk

return StreamingResponse(
    file_iterator(),
    media_type="application/zip",
    headers={"Accept-Ranges": "bytes"}
)
```

**Production (mit Nginx X-Accel-Redirect):**
```python
if os.getenv("USE_NGINX_ACCEL", "false").lower() == "true":
    return JSONResponse(
        content={},
        headers={
            "X-Accel-Redirect": f"/internal/game_files/file.zip",
            "Content-Disposition": f"attachment; filename=file.zip"
        }
    )
```

### 5. Models & Database

**Pydantic Models (Requests/Responses):**
```python
class GameVersion(BaseModel):
    version: str
    downloadUrl: str
    releaseNotes: str
    fileSize: int
    available: bool
```

**SQLAlchemy 2.0 ORM Models (Database):**

ORM-Modelle leben unter `authsvc/models_orm/` und erben von der gemeinsamen `Base` in `authsvc/db/postgres.py`. Neue Tabellen müssen in `migrations/env.py` importiert werden, damit Alembic-Autogenerate sie sieht.

```python
# authsvc/models_orm/user.py
import datetime, uuid
from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from authsvc.db.postgres import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    selected_skin: Mapped[str] = mapped_column(
        String(100), nullable=False, default="mullins_jungle"
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
```

**Repository-Pattern:** Routes greifen niemals direkt auf ORM-Modelle zu. Statt dessen über das `UserRepository`-Protocol in `authsvc/repositories/protocols.py` und Pydantic-DTOs. Konkrete Implementierung: `authsvc/repositories/postgres/user_repository.py`. Wiring via `Depends(get_user_repo)` aus `authsvc/dependencies.py`.

### 6. Environment Variables

**Wichtige Vars (in .env oder docker-compose):**
```
JWT_SECRET=your-secret-key-min-32-bytes
POSTGRES_DSN=postgresql+psycopg://sof2:sof2_local_dev@127.0.0.1:5433/sof2_master
GAME_FILES_DIR=./game_files
UPLOAD_TEMP_DIR=./upload_temp
USE_NGINX_ACCEL=false  # true in production
```

---

## Feature-Spezifikationen

### A. Authentication

**Endpoints:**
- `POST /api/registerUser` - Registrierung
- `POST /api/loginUser` - Login (gibt JWT Token)
- `POST /api/refreshUser` - Token Refresh
- `POST /api/logoutUser` - Logout

**Token Expire:** 900 Sekunden (15 Minuten)

### B. Game Downloads

**Endpoints:**
- `GET /api/game/version` - Version Info abrufen
- `GET /api/game/download/{version}` - Download (authentifiziert)

**Datei-Location:** `./game_files/RemakeSoF-{version}.zip`

**Naming Convention:** `RemakeSoF-1.0.0.zip`, `RemakeSoF-1.0.1.zip`, etc.

### C. Game Servers

**Endpoints:**
- `POST /api/registerServer` - Container starten
- `POST /api/stopServer` - Container stoppen
- `GET /api/servers` - Liste aller Server

**Details:**
- Nutzt Docker API (`/var/run/docker.sock`)
- Image: `sof2_server:latest`
- UDP Port: 7777 (intern), variable extern

### D. Mods System (Planned)

```python
@app.get("/api/mods")
def list_mods() -> JSONResponse:
    """Liste verfügbarer Mods"""

@app.get("/api/mod/download/{mod_id}")
async def download_mod(mod_id: str, user_id: str = Depends(...)):
    """Download einzelnen Mod"""

@app.post("/api/workshop/submit")
def submit_mod(mod: WorkshopMod, user_id: str = Depends(...)):
    """User uploaded Mod"""
```

---

## Testing

**Test-Script:** `test_download.py`

```bash
# Dependencies
pip install requests

# Ausführen
python test_download.py
```

**Manuell mit curl:**
```bash
# Login
curl -X POST http://localhost:8000/api/loginUser \
  -H "Content-Type: application/json" \
  -d '{"username":"test","email":"test@test.com","password":"123"}'

# Download
curl -H "Authorization: Bearer YOUR_TOKEN" \
  http://localhost:8000/api/game/download/1.0.0 \
  -o game.zip
```

---

## Deployment

**Development:**
```bash
cd master
pip install -r requirements.txt
uvicorn app:app --reload
```

**Datenbank-Migrationen (Alembic):**
```bash
alembic upgrade head                                  # alle Migrationen anwenden
alembic revision --autogenerate -m "describe change"  # neue Migration aus ORM-Diff
alembic downgrade -1                                  # letzte Migration zurückrollen
```

**Docker / Podman:**
```bash
docker-compose up
# oder mit Nginx
docker-compose up nginx master postgres
```

**Production:**
- `USE_NGINX_ACCEL=true` (setzen in docker-compose.yml)
- Nginx handhabt alle File Downloads
- FastAPI nur für API Requests

---

## Common Patterns

### Pattern 1: Authenticated Endpoint
```python
from uuid import UUID
from authsvc.dependencies import get_user_repo
from authsvc.repositories.protocols import UserRepository

@app.post("/api/some/endpoint")
def my_endpoint(
    request: MyRequest,
    user_id: str = Depends(decode_token_get_userid),
    repo: UserRepository = Depends(get_user_repo),
):
    user = repo.get_by_id(UUID(user_id))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return JSONResponse(content={"status": "ok"})
```

### Pattern 2: File Streaming
```python
@app.get("/api/download/{file_id}")
async def download_file(
    file_id: str,
    user_id: str = Depends(decode_token_get_userid)
):
    file_path = get_file_path(file_id)
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        path=str(file_path),
        filename=file_path.name,
        media_type="application/octet-stream"
    )
```

### Pattern 3: Validation
```python
from pydantic import field_validator

class Request(BaseModel):
    value: str
    
    @field_validator('value')
    def value_not_empty(cls, v):
        if not v.strip():
            raise ValueError('Value cannot be empty')
        return v

@app.post("/api/endpoint")
def endpoint(req: Request):
    # req.value ist validiert
    pass
```

---

## Performance Considerations

1. **Async für I/O-intensive Operationen**
   ```python
   async def download_game(...):
       async with aiofiles.open(...) as f:
           # Async file operations
   ```

2. **Streaming für große Dateien**
   - Nutze `StreamingResponse` statt komplette Datei in Memory zu laden

3. **Caching**
   - Version Info: static (ändert sich selten)
   - Mod Lists: cached (mit TTL)

4. **Database**
   - Indizes auf häufigen Lookups (`username`, `email` sind bereits `unique=True` → automatisch indiziert)
   - Connection Pooling via SQLAlchemy `create_engine(pool_size=..., max_overflow=..., pool_pre_ping=True)` — siehe `authsvc/db/postgres.py`

---

## Security Best Practices

1. **JWT Secret:** Min. 32 Bytes, zufällig generiert (PyJWT loggt `InsecureKeyLengthWarning` bei <32 Bytes)
2. **Password Hashing:** argon2id über passlib (siehe `authsvc/security.py`). Parameter sind explizit gepinnt nach OWASP 2023: `memory_cost=65536` (64 MiB), `time_cost=3`, `parallelism=1`. Plaintext-Cap: `MAX_PASSWORD_BYTES = 1024` (DoS-Schutz). Kein bcrypt-Fallback — wurde mit der Mongo-Migration entfernt.
3. **CORS:** Nur trusted Origins (`http://localhost:1420`, `tauri://localhost`)
4. **Input Validation:** Pydantic Models für alle Inputs
5. **Rate Limiting:** TODO - implementieren für Production
6. **HTTPS:** In Production zwingend erforderlich

---

## Repository Links

- **Frontend:** https://github.com/anatoli308/gamelauncher (Tauri)
- **Backend:** https://github.com/anatoli308/authserver (FastAPI - this repo)

---

## Checkliste für neue Features

- [ ] Endpoint definiert (`/api/...`)
- [ ] Pydantic Model für Request/Response
- [ ] Authentication (falls nötig)
- [ ] Error Handling
- [ ] Unit Tests in `test_download.py` oder ähnlich
- [ ] Documentation in diesem File
- [ ] SQLAlchemy-ORM-Modell in `authsvc/models_orm/` + Alembic-Migration (falls Datenbank nötig)
- [ ] Repository-Implementation in `authsvc/repositories/postgres/` falls neue Persistenz-Operationen
- [ ] Docker-Image testet Feature

---

## Kontakt & Fragen

Bei Fragen zur Architektur oder Implementierung: siehe Issue im Repository.
