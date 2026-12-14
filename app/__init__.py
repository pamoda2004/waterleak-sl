"""WaterLeak SL app package.

Settings such as GEMINI_API_KEY are read from a file called `.env` in the project folder,
so they do not have to be typed in the terminal every time. This runs before any other
module of the app is imported. A value already set in the terminal wins over the file.
"""
import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env(path=ENV_FILE):
    """Read KEY=VALUE lines. Blank lines and lines starting with # are ignored."""
    if not path.exists():
        return []
    loaded = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():  # utf-8-sig: Notepad may add a BOM
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


_loaded = load_env()
if _loaded:
    print(f"[config] Loaded from .env: {', '.join(_loaded)}")  # names only, never the values
