"""Tests for the VR environment-image endpoints (routes/vr_environments.py).

Routes under test:
  - GET /api/vr/environments            (picker listing, index-addressed URLs)
  - GET /api/vr/environments/image      (raw equirect image bytes)
  - GET /api/vr/environments/thumb      (ffmpeg thumbnail, thread-pooled)

The environments folder lives under --user-data-dir, driven through the
shared user-data-dir plumbing (same fixture style as test_slideshow_api.py).
"""

import base64
import os
import tempfile
from urllib.parse import quote

import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from services.paths import set_user_data_dir
import routes.vr_environments as vrenv

# A 2x2 black PNG — real image bytes so FileResponse sniffs image/*.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91Jpz"
    "AAAAF0lEQVR4nGP6z4DAwMDABQDMDQEBQMKjgAAAAABJRU5ErkJggg=="
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def tmp_user_data():
    with tempfile.TemporaryDirectory() as td:
        yield td


@pytest.fixture(autouse=True)
def reset_state():
    set_user_data_dir(None)
    vrenv._listing_cache = None
    yield
    set_user_data_dir(None)
    vrenv._listing_cache = None


def make_env_photos(user_dir: str, names) -> str:
    env_dir = os.path.join(user_dir, "environments")
    os.makedirs(env_dir, exist_ok=True)
    for name in names:
        with open(os.path.join(env_dir, name), "wb") as f:
            f.write(PNG_BYTES)
    return env_dir


# --- GET /api/vr/environments ------------------------------------------------

async def test_listing_not_configured_without_user_data_dir(client):
    res = await client.get("/api/vr/environments")
    assert res.status_code == 200
    assert res.json() == {"configured": False, "dir": None, "items": []}


async def test_listing_creates_folder_and_sorts_naturally(client, tmp_user_data):
    env_dir = make_env_photos(tmp_user_data, [
        "env2.png", "env10.png", "env1.png",
        "space day.jpg",
        ".hidden.png",   # dot-file skipped
        "notes.txt",     # non-image skipped
    ])
    os.mkdir(os.path.join(env_dir, "sub"))  # directories skipped
    set_user_data_dir(tmp_user_data)
    body = (await client.get("/api/vr/environments")).json()
    assert body["configured"] is True
    assert body["dir"] == env_dir
    assert [it["name"] for it in body["items"]] == [
        "env1.png", "env2.png", "env10.png", "space day.jpg",
    ]
    assert [it["index"] for it in body["items"]] == [0, 1, 2, 3]
    # URLs are index-addressed with the name mismatch guard + cache-buster.
    assert body["items"][3]["imageUrl"] == (
        "/api/vr/environments/image?i=3&name=space%20day.jpg&v=" + _bust()
    )
    assert body["items"][0]["thumbUrl"].startswith(
        "/api/vr/environments/thumb?i=0&name=env1.png&w=384&v="
    )


async def test_listing_empty_folder_ok(client, tmp_user_data):
    make_env_photos(tmp_user_data, [])
    set_user_data_dir(tmp_user_data)
    body = (await client.get("/api/vr/environments")).json()
    assert body == {"configured": True, "dir": os.path.join(tmp_user_data, "environments"), "items": []}


def _bust() -> str:
    from routes.remote import _BOOT_TOKEN
    return _BOOT_TOKEN


# --- GET /api/vr/environments/image ------------------------------------------

async def test_image_serves_bytes(client, tmp_user_data):
    make_env_photos(tmp_user_data, ["a.png", "b.png"])
    set_user_data_dir(tmp_user_data)
    res = await client.get("/api/vr/environments/image?i=1&name=b.png")
    assert res.status_code == 200
    assert res.content == PNG_BYTES
    assert res.headers["content-type"] == "image/png"
    assert res.headers["cache-control"] == "no-cache"


async def test_image_index_out_of_range_404(client, tmp_user_data):
    make_env_photos(tmp_user_data, ["a.png"])
    set_user_data_dir(tmp_user_data)
    assert (await client.get("/api/vr/environments/image?i=1")).status_code == 404
    assert (await client.get("/api/vr/environments/image?i=-1")).status_code == 404


async def test_image_name_mismatch_404(client, tmp_user_data):
    make_env_photos(tmp_user_data, ["a.png"])
    set_user_data_dir(tmp_user_data)
    res = await client.get("/api/vr/environments/image?i=0&name=evil.png")
    assert res.status_code == 404


async def test_image_404_without_user_data_dir(client):
    assert (await client.get("/api/vr/environments/image?i=0")).status_code == 404


async def test_image_deleted_file_404(client, tmp_user_data):
    env_dir = make_env_photos(tmp_user_data, ["a.png"])
    set_user_data_dir(tmp_user_data)
    # Inside the listing TTL the cached name survives but the file is gone.
    os.remove(os.path.join(env_dir, "a.png"))
    assert (await client.get("/api/vr/environments/image?i=0&name=a.png")).status_code == 404


# --- GET /api/vr/environments/thumb -------------------------------------------

async def test_thumb_serves_jpeg_with_clamped_width(client, tmp_user_data, tmp_path, monkeypatch):
    env_dir = make_env_photos(tmp_user_data, ["a.png"])
    set_user_data_dir(tmp_user_data)

    # Patch the module attribute — the endpoint's import is a lazy
    # in-function one, and this keeps the suite ffmpeg-free.
    import services.ffmpeg as ffmpeg_mod
    dims = []

    def fake_gen(image_path, max_dim):
        assert image_path == os.path.join(env_dir, "a.png")
        dims.append(max_dim)
        out = tmp_path / "thumb.jpg"
        out.write_bytes(b"\xff\xd8\xff\xe0fake")
        return str(out)

    monkeypatch.setattr(ffmpeg_mod, "generate_photo_thumbnail", fake_gen)

    res = await client.get("/api/vr/environments/thumb?i=0&name=a.png&w=384")
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert res.headers["cache-control"] == "public, max-age=300"
    assert res.content == b"\xff\xd8\xff\xe0fake"

    await client.get("/api/vr/environments/thumb?i=0&w=9999")
    await client.get("/api/vr/environments/thumb?i=0&w=10")
    assert dims == [384, 512, 64]  # clamped into the 64..512 box


async def test_thumb_maps_generation_failures(client, tmp_user_data, monkeypatch):
    make_env_photos(tmp_user_data, ["a.png"])
    set_user_data_dir(tmp_user_data)
    import services.ffmpeg as ffmpeg_mod

    def fake_missing(image_path, max_dim):
        raise FileNotFoundError(image_path)

    monkeypatch.setattr(ffmpeg_mod, "generate_photo_thumbnail", fake_missing)
    res = await client.get("/api/vr/environments/thumb?i=0")
    assert res.status_code == 404

    def fake_failed(image_path, max_dim):
        raise RuntimeError("ffmpeg photo-thumbnail failed: boom")

    monkeypatch.setattr(ffmpeg_mod, "generate_photo_thumbnail", fake_failed)
    res = await client.get("/api/vr/environments/thumb?i=0")
    assert res.status_code == 502
    assert "boom" not in res.text  # ffmpeg stderr never surfaced to clients
