"""
Shared Jinja2 template configuration and static asset cache-busting helpers.
"""

import hashlib
from functools import lru_cache
from pathlib import Path

from fastapi.templating import Jinja2Templates

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"


@lru_cache(maxsize=64)
def _hash_static_file(relative_path: str, mtime_ns: int, size: int) -> str:
    """Compute a short deterministic content hash keyed by mtime_ns and size."""
    target = STATIC_DIR / relative_path
    return hashlib.sha256(target.read_bytes()).hexdigest()[:10]


def static_url(path: str) -> str:
    """
    Return a versioned '/static/<path>?v=<hash>' URL for cache busting.

    Automatically updates when a file changes on disk and stays stable across
    requests and restarts when unchanged so browsers can cache efficiently.
    """
    clean_path = path.lstrip("/")
    if clean_path.startswith("static/"):
        clean_path = clean_path[len("static/"):]

    static_root = STATIC_DIR.resolve()
    target = (STATIC_DIR / clean_path).resolve()
    try:
        target.relative_to(static_root)
        stat = target.stat()
    except (ValueError, OSError):
        return f"/static/{clean_path}"

    version = _hash_static_file(clean_path, stat.st_mtime_ns, stat.st_size)
    return f"/static/{clean_path}?v={version}"


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["static_url"] = static_url
