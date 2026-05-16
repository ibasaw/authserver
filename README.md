# RemakeSoF AuthServer

FastAPI backend for the RemakeSoF ecosystem.

This service provides user authentication, master-server style server registration and browsing, game version metadata, manifest delivery, package downloads, patch generation, and upload/finalization endpoints for shipped builds.

## What It Does

- Registers and authenticates users with JWT
- Stores user data in PostgreSQL via SQLAlchemy 2.0, with Alembic-managed schema
- Accepts dedicated server registration and heartbeat updates
- Exposes server browser endpoints for the game client
- Serves game package metadata and manifests
- Streams full package downloads
- Builds patch archives for partial updates
- Finalizes uploaded builds into the package directory structure used by the launcher

## Stack

- Python 3.12
- FastAPI
- SQLAlchemy 2.0 (declarative, typed)
- Alembic (schema migrations)
- PostgreSQL 18 (driver: `psycopg[binary]` 3.x)
- passlib + argon2 (password hashing — argon2id only)
- PyJWT
- aiofiles
- optional `zstandard` support for `.tar.zst` archives

## Related Repositories

- `gamelauncher` consumes this API for login, version checks, installs, patching, and launch preparation
- `RemakeSoF` produces the game builds that are packaged and distributed through this service

## Project Layout

```text
authserver/
├── app.py                       # All FastAPI routes (auth, server browser, distribution, upload)
├── requirements.txt
├── alembic.ini
├── authsvc/
│   ├── db/
│   │   └── postgres.py          # Engine, sessionmaker, shared DeclarativeBase
│   ├── models_orm/
│   │   └── user.py              # SQLAlchemy 2.0 ORM models (one file per table)
│   ├── repositories/
│   │   ├── protocols.py         # UserRepository Protocol + UserDTO (Pydantic)
│   │   └── postgres/
│   │       └── user_repository.py
│   ├── dependencies.py          # FastAPI Depends wiring (get_session, get_user_repo)
│   └── security.py              # argon2id hash / verify / needs_rehash
├── migrations/
│   ├── env.py
│   └── versions/
├── game_files/
│   ├── client/
│   ├── assets/
│   └── server/
├── upload_temp/
└── README.md
```

The legacy top-level `models/` directory (MongoEngine `Document` classes for Inventory/Server/Skin/User) has been removed as part of the migration to PostgreSQL. New persistent tables should be added under `authsvc/models_orm/` and registered for Alembic autogenerate in `migrations/env.py`.

## Main Capabilities

### Authentication

- `POST /api/registerUser`
- `POST /api/loginUser`
- `POST /api/logoutUser`
- `POST /api/refreshUser`

JWTs are used for authenticated launcher flows.

### Server Browser

- `POST /api/registerServer`
- `PUT /api/heartbeat/{server_id}`
- `DELETE /api/removeServer/{server_id}`
- `GET /api/servers`

The server list supports both real registered servers and mock fallback data for development.

### Game Distribution

- `GET /api/game/version`
- `GET /api/game/manifest/{build_type}/{version}`
- `GET /api/game/download/{build_type}/{version}`
- `POST /api/game/patch/{build_type}/{version}`

Supported build types are currently centered around `client`, `assets`, and `server`.

### Upload and Finalization

- `POST /api/game/upload/init`
- `POST /api/game/upload/{upload_id}/finalize`
- `GET /api/game/upload/{upload_id}/status`

These endpoints support the packaging flow used to publish new launcher-consumable builds.

## Environment Variables

The service reads configuration from environment variables.

Important values:

```env
POSTGRES_DSN=postgresql+psycopg://sof2:sof2_local_dev@127.0.0.1:5433/sof2_master
JWT_SECRET=replace-with-a-random-32-byte-secret
GAME_FILES_DIR=./game_files
UPLOAD_TEMP_DIR=./upload_temp
```

`POSTGRES_DSN` is consumed both by the running app (`authsvc/db/postgres.py`) and by Alembic (`migrations/env.py` overrides `sqlalchemy.url` from `alembic.ini` when the variable is set). The default DSN baked into the code points at a local development instance and is only intended for local use.

## Local Development

Create a virtual environment and install dependencies:

```bash
python -m venv .venv
source .venv/bin/activate            # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Bring up a local PostgreSQL 18 instance that matches `POSTGRES_DSN` (database `sof2_master`, user `sof2`). If you are using the shared `Postgres18` Podman container (see *Database bring-up*), create the user and database once with:

```bash
podman exec -it Postgres18 psql -U root -c "CREATE USER sof2 WITH PASSWORD 'sof2_local_dev';"
podman exec -it Postgres18 psql -U root -c "CREATE DATABASE sof2_master OWNER sof2;"
```

With the database reachable, apply migrations before first run:

```bash
alembic upgrade head
```

Run the API locally:

```bash
fastapi dev app.py
```

Or with uvicorn directly:

```bash
uvicorn app:app --reload --port 8001
```

Default local URL:

```text
http://localhost:8001
```

## Database Migrations (Alembic)

```bash
# Apply all pending migrations
alembic upgrade head

# Create a new migration after editing an ORM model in authsvc/models_orm/
alembic revision --autogenerate -m "describe change"

# Roll back the most recent migration
alembic downgrade -1
```

Notes:

- New ORM models must be imported by `migrations/env.py` so they are registered on `Base.metadata` before autogenerate runs.
- The baseline migration `migrations/versions/11dc33aeb939_initial_users_table.py` creates the `users` table.

## Game File Layout

The launcher expects versioned package content under `game_files/`.

Example structure:

```text
game_files/
├── client/
│   └── 0.1.0/
│       ├── manifest-client-0.1.0.json
│       └── RemakeSoF-client-0.1.0.tar.zst
├── assets/
│   └── 0.1.0/
└── server/
    └── 1.0.0/
        ├── manifest-server-1.0.0.json
        └── RemakeSoF-server-1.0.0.tar.zst
```

## Notes on Behavior

- The service semantically sorts versions when selecting the latest package
- Full archives are preferred for larger changes
- Patch archives are generated for targeted file updates
- CORS is currently configured for the local launcher UI and Tauri origin

## Security Notes

Before making this repository public, fix the following first:

- remove the hardcoded fallback JWT secret from `app.py`
- ensure no real secrets are committed
- rotate any secret that may already have been used with the fallback value

This backend is functional, but it still needs production hardening such as rate limiting, stronger secret handling, and a more defensive auth configuration.

## Current Status

Good enough for local integration and active development.

Still not production-grade in its current form:

- hardcoded local defaults (including the development PostgreSQL DSN in `authsvc/db/postgres.py`)
- weak JWT secret fallback in code
- limited security hardening
- mixed dev and production concerns inside one app module

## License

No license has been added yet.

Add one before making the repository public.