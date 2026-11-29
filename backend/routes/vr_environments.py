"""VR environment images — 360° equirectangular backdrops for the WebXR client.

The user drops panorama photos (Poly Haven et al., any 2:1 equirectangular
JPEG/PNG/WebP) into ``<user_data_dir>/environments/``; the VR client lists
them in a modal picker and applies the chosen one as ``scene.background``.

Security model follows the slideshow media endpoints: no raw filesystem
path ever appears in a URL. The listing is cached and images are addressed
by their INDEX in that listing (plus the file name as a mismatch guard), so
a request cannot traverse outside the environments folder.
"""

import os
import time
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from routes.remote import _BOOT_TOKEN
from routes.slideshow import is_slideshow_image_name, natural_compare_key
from services.paths import get_user_data_dir

router = APIRouter()

MAX_ENVIRONMENTS = 500
_LIST_TTL_S = 5.0

# (monotonic_ts, filenames natural-sorted) — also the index space the
# image/thumb endpoints resolve against, like the slideshow listing cache.
_listing_cache: tuple[float, list[str]] | None = None


def environments_dir() -> str | None:
    """``<user_data_dir>/environments/`` or None when no user data dir is set."""
    base = get_user_data_dir()
    if not base:
        return None
    return os.path.join(base, "environments")


def _list_environments() -> list[str]:
    """Refreshed-on-TTL listing of environment image file names (shallow,
    dot-files skipped, natural sort). Raises OSError if the folder cannot
    be created or read."""
    global _listing_cache
    now = time.monotonic()
    if _listing_cache and now - _listing_cache[0] < _LIST_TTL_S:
        return _listing_cache[1]
    env_dir = environments_dir()
    names: list[str] = []
    if env_dir is not None:
        os.makedirs(env_dir, exist_ok=True)
        with os.scandir(env_dir) as it:
            for entry in it:
                if not is_slideshow_image_name(entry.name):
                    continue
                if not entry.is_file():
                    continue
                names.append(entry.name)
                if len(names) >= MAX_ENVIRONMENTS:
                    break
        names.sort(key=natural_compare_key)
    _listing_cache = (now, names)
    return names


def _resolve_env_image(i: int, name: str | None) -> str:
    """Index-addressed resolve into the environments folder (traversal-safe).

    The index must match the cached listing AND — when supplied — the file
    name recorded at that index, so a stale client never grabs whatever
    file shifted into its slot.
    """
    env_dir = environments_dir()
    if env_dir is None:
        raise HTTPException(status_code=404, detail="environments not configured")
    names = _list_environments()
    if i < 0 or i >= len(names):
        raise HTTPException(status_code=404, detail="environment not found")
    fname = names[i]
    if name is not None and name != fname:
        raise HTTPException(status_code=404, detail="environment listing changed")
    # Re-extension-guard the cached name (defense-in-depth, like slideshow).
    if not is_slideshow_image_name(fname):
        raise HTTPException(status_code=404, detail="environment not found")
    path = os.path.join(env_dir, fname)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="environment file missing")
    return path


@router.get("/api/vr/environments")
def list_environments():
    """Picker listing: index-addressed items with ready-made URLs.

    ``configured: false`` when the backend runs without ``--user-data-dir``
    (there is nowhere to keep environment files); the VR picker shows the
    hint instead of a grid.
    """
    env_dir = environments_dir()
    if env_dir is None:
        return {"configured": False, "dir": None, "items": []}
    try:
        names = _list_environments()
    except OSError:
        raise HTTPException(status_code=500, detail="cannot read environments folder")
    bust = _BOOT_TOKEN
    items = []
    for idx, fname in enumerate(names):
        q = f"i={idx}&name={quote(fname)}"
        items.append({
            "index": idx,
            "name": fname,
            "imageUrl": f"/api/vr/environments/image?{q}&v={bust}",
            "thumbUrl": f"/api/vr/environments/thumb?{q}&w=384&v={bust}",
        })
    return {"configured": True, "dir": env_dir, "items": items}


@router.get("/api/vr/environments/image")
def environment_image(i: int = Query(...), name: str | None = Query(default=None)):
    """Serve one environment image (the raw 2:1 equirect the client textures)."""
    path = _resolve_env_image(i, name)
    # Cached listings go stale on the TTL, not on file edits: always
    # revalidate, and ETag/Last-Modified (FileResponse) lets unchanged
    # files resolve to a 304.
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@router.get("/api/vr/environments/thumb")
def environment_thumb(i: int = Query(...), w: int = Query(384),
                      name: str | None = Query(default=None)):
    """Picker thumbnail via the ffmpeg photo-thumbnail pipeline.

    Plain ``def`` on purpose: the ffmpeg decode is blocking, so FastAPI
    must run it in the thread pool, not the event loop. Resolves through
    the cached listing first — the environments folder is not a browse
    root, so the slideshow ``/thumb`` path validation does not apply.
    """
    path = _resolve_env_image(i, name)
    max_dim = min(512, max(64, w))
    from services.ffmpeg import generate_photo_thumbnail
    try:
        thumb_path = generate_photo_thumbnail(path, max_dim)
    except FileNotFoundError:
        # No ffmpeg on this machine: the picker falls back to its glyph tile.
        raise HTTPException(status_code=404, detail="thumbnail unavailable")
    except RuntimeError:
        raise HTTPException(status_code=502, detail="thumbnail generation failed")
    return FileResponse(thumb_path, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=300"})
