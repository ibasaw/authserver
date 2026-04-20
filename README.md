# RemakeSoF AuthServer

FastAPI backend for the RemakeSoF ecosystem.

This service provides user authentication, master-server style server registration and browsing, game version metadata, manifest delivery, package downloads, patch generation, and upload/finalization endpoints for shipped builds.

## What It Does

- Registers and authenticates users with JWT
- Stores user data in MongoDB via MongoEngine
- Accepts dedicated server registration and heartbeat updates
- Exposes server browser endpoints for the game client
- Serves game package metadata and manifests
- Streams full package downloads
- Builds patch archives for partial updates
- Finalizes uploaded builds into the package directory structure used by the launcher

## Stack

- Python
- FastAPI
- MongoEngine
- MongoDB
- bcrypt
- PyJWT
- aiofiles
- optional `zstandard` support for `.tar.zst` archives

## Related Repositories

- `gamelauncher` consumes this API for login, version checks, installs, patching, and launch preparation
- `RemakeSoF` produces the game builds that are packaged and distributed through this service

## Project Layout

```text
authserver/
├── app.py
├── requirements.txt
├── models/
│   ├── Inventory.py
│   ├── Server.py
│   ├── Skin.py
│   └── User.py
├── game_files/
│   ├── client/
│   ├── assets/
│   └── server/
├── upload_temp/
└── README.md
```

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
MONGO_CONN_STR=mongodb://localhost:27017/sof2_master
JWT_SECRET=replace-with-a-random-secret
GAME_FILES_DIR=./game_files
UPLOAD_TEMP_DIR=./upload_temp
```

## Local Development

Create a virtual environment and install dependencies:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Run the API locally:

```bash
fastapi dev app.py
```

Or with uvicorn directly:

```bash
uvicorn app:app --reload
```

Default local URL:

```text
http://localhost:8000
```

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

- hardcoded local defaults
- weak secret fallback in code
- limited security hardening
- mixed dev and production concerns inside one app module

## License

No license has been added yet.

Add one before making the repository public.