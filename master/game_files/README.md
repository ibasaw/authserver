# Game Files Directory

This directory stores game version files for download via FastAPI.

## Structure

```
game_files/
├── RemakeSoF-1.0.0.zip    ← Game version 1.0.0
├── RemakeSoF-1.0.1.zip    ← Game version 1.0.1
└── README.md
```

## Adding New Game Versions

1. Build your game
2. Create a ZIP archive: `RemakeSoF-{version}.zip`
3. Place it in this directory
4. Update the version in `app.py` → `get_game_version()` endpoint

## File Naming Convention

**Format:** `RemakeSoF-{version}.zip`

Examples:
- `RemakeSoF-1.0.0.zip`
- `RemakeSoF-1.2.3.zip`
- `RemakeSoF-2.0.0-beta.zip`

## Download URL

Files are accessible via:
```
GET /api/game/download/{version}
Authorization: Bearer <JWT_TOKEN>
```

Example:
```bash
curl -H "Authorization: Bearer eyJ..." \
     http://localhost:8000/api/game/download/1.0.0 \
     -o game.zip
```

## Production Deployment

For production, mount this directory as a Docker volume:

```yaml
volumes:
  - ./game_files:/app/game_files:ro  # Read-only
```

## Storage Requirements

Ensure sufficient disk space:
- Each game version: ~500MB - 2GB
- Keep 2-3 versions for rollback: ~2-6GB total
