"""Tests for the life-size face/pose metadata endpoint
GET /api/remote/slideshow/face/{token}/{index} (routes/slideshow.py).

Detection itself (services/photo_faces.detect_photo) is monkeypatched — the
route must pass the right file through and forward whatever dict comes back
without ever 5xx-ing on detection outcomes; the guards (folder configured,
token match, index bounds, image extension, file exists) are the contract
the VR client relies on.
"""

import base64
import json
import os
import tempfile

import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from services.paths import set_user_data_dir
import routes.slideshow as sl
import services.photo_faces as photo_faces

# A 2x2 black PNG — extension/size only matter here (detection is faked).
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91Jpz"
    "AAAAF0lEQVR4nGP6z4DAwMDABQDMDQEBQMKjgAAAAABJRU5ErkJggg=="
)

FOUND_PAYLOAD = {
    "found": True, "available": True, "method": "full",
    "w": 1200, "h": 1600, "pupil_px": 81.5, "eye_x": 600.0, "eye_y": 400.0,
    "crown_y": 300.0, "sole_y": 1550.0, "roll_deg": 1.2, "mm_per_px": 0.773,
    "plane_w": 0.928, "plane_h": 1.237, "clamped": False,
    "height_mm": 1724.0, "anchor": "floor",
}
NONE_PAYLOAD = {"found": False, "available": True, "method": "none"}
MULTI_PAYLOAD = {"found": False, "available": True, "method": "multiple"}
UNAVAILABLE_PAYLOAD = {"found": False, "available": False}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture(autouse=True)
def reset_state():
    set_user_data_dir(None)
    sl._listing_cache.clear()
    yield
    set_user_data_dir(None)
    sl._listing_cache.clear()


def make_folder(user_dir: str) -> str:
    """Create a slideshow folder + config.json pointing at it. Returns the
    image folder path. Natural sort order: photo1, photo2, photo10."""
    img_dir = os.path.join(user_dir, "photos")
    os.makedirs(img_dir, exist_ok=True)
    for name in ("photo2.jpg", "photo10.jpg", "photo1.jpg", "notes.txt", ".hidden.jpg"):
        with open(os.path.join(img_dir, name), "wb") as f:
            f.write(PNG_BYTES)
    config = {"settings": {"player": {"slideshowFolder": img_dir}}}
    with open(os.path.join(user_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump(config, f)
    return img_dir


# --- guards -------------------------------------------------------------------

async def test_face_404_when_no_folder_configured(client):
    res = await client.get("/api/remote/slideshow/face/anything/0")
    assert res.status_code == 404


async def test_face_404_on_token_mismatch(client, tmp_path):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    res = await client.get(f"/api/remote/slideshow/face/deadbeefdeadbeef/0")
    assert res.status_code == 404
    # The correct token works (detection stubbed below-style not needed: 404 vs 200 guard contrast).
    good = sl.folder_token(folder)
    assert good != "deadbeefdeadbeef"


async def test_face_404_on_index_out_of_range(client, tmp_path):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    token = sl.folder_token(folder)
    # 3 images after extension/dotfile filtering.
    res = await client.get(f"/api/remote/slideshow/face/{token}/3")
    assert res.status_code == 404
    # Negative indices never match the route's int converter -> 404 either way.
    res = await client.get(f"/api/remote/slideshow/face/{token}/-1")
    assert res.status_code == 404
    # Non-numeric index fails FastAPI validation (422) — never a detection run.
    res = await client.get(f"/api/remote/slideshow/face/{token}/abc")
    assert res.status_code == 422


async def test_face_404_when_file_deleted_after_listing(client, tmp_path, monkeypatch):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    # Freeze the listing, then remove the file: the isfile guard still 404s.
    sl._listing_cache[sl.folder_token(folder)] = (__import__("time").monotonic(), [
        os.path.join(folder, "photo1.jpg"),
    ])
    os.remove(os.path.join(folder, "photo1.jpg"))
    res = await client.get(f"/api/remote/slideshow/face/{sl.folder_token(folder)}/0")
    assert res.status_code == 404


# --- payload pass-through -------------------------------------------------------

async def test_face_returns_found_payload_verbatim(client, tmp_path, monkeypatch):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    calls = []

    def fake_detect(path):
        calls.append(path)
        return FOUND_PAYLOAD

    monkeypatch.setattr(photo_faces, "detect_photo", fake_detect)
    token = sl.folder_token(folder)
    res = await client.get(f"/api/remote/slideshow/face/{token}/1")
    assert res.status_code == 200
    assert res.json() == FOUND_PAYLOAD
    # Index 1 of the naturally sorted listing is photo2.jpg.
    assert calls == [os.path.join(folder, "photo2.jpg")]


async def test_face_no_person_200(client, tmp_path, monkeypatch):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    monkeypatch.setattr(photo_faces, "detect_photo", lambda p: NONE_PAYLOAD)
    res = await client.get(f"/api/remote/slideshow/face/{sl.folder_token(folder)}/0")
    assert res.status_code == 200
    assert res.json() == NONE_PAYLOAD


async def test_face_multiple_people_200(client, tmp_path, monkeypatch):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    monkeypatch.setattr(photo_faces, "detect_photo", lambda p: MULTI_PAYLOAD)
    res = await client.get(f"/api/remote/slideshow/face/{sl.folder_token(folder)}/2")
    assert res.status_code == 200
    assert res.json() == MULTI_PAYLOAD


async def test_face_detector_unavailable_200(client, tmp_path, monkeypatch):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    monkeypatch.setattr(photo_faces, "detect_photo", lambda p: UNAVAILABLE_PAYLOAD)
    res = await client.get(f"/api/remote/slideshow/face/{sl.folder_token(folder)}/0")
    assert res.status_code == 200
    assert res.json() == UNAVAILABLE_PAYLOAD


# --- listing token used by the client ----------------------------------------

async def test_images_listing_exposes_folder_token(client, tmp_path):
    set_user_data_dir(str(tmp_path))
    folder = make_folder(str(tmp_path))
    res = await client.get("/api/remote/slideshow/images")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 3
    assert body["token"] == sl.folder_token(folder)
    assert len(body["images"]) == 3
