"""Face + pose detection for life-size VR slideshow display.

Ported (with simplifications) from FullScale VR Photo Gallery (FSVG,
MIT-licensed, https://github.com/electrist9/fullscalevrphotogallery)
`server/facedetect.py`. Uses MediaPipe Tasks FaceLandmarker and
PoseLandmarker. mediapipe/pillow are optional dependencies imported
lazily: when they (or the model files) are unavailable every public
function degrades to `available: false` instead of breaking the server.

Policy (project decision): a photo with two or more detected faces is
treated as a NO-FACE ("multiple") photo — life-size display only applies
to single-person photos. Full/upper-body verdicts follow FSVG: a pose
sole_y only counts when it passes the sole-validity gates (below the
eyes, same person as the face, plausible hip/crown anatomy), so
half-body photos with extrapolated feet stay upper-body.

Results are cached in a small SQLite database (persistent: detection
costs ~0.5-1.5 s per photo and a library can hold 50k photos). Negative
results ("no face", "multiple") are cached too. Cache rows are keyed by
sha1(absolute path) and validated by (mtime_ns, size, FACE_DETECT_VERSION).
"""

import hashlib
import logging
import math
import os
import sqlite3
import tempfile
import threading
import time
import urllib.request
from collections import OrderedDict

from . import photo_scale
from .paths import get_user_data_dir

log = logging.getLogger(__name__)

# Bump when the detection pipeline changes so stale rows are recomputed.
# v2: FSVG-parity sole validity gates + yaw-corrected pupil distance.
FACE_DETECT_VERSION = 2

# Long side of the image fed to MediaPipe. FSVG detects at full resolution;
# we cap at 3072 for memory/speed on huge upscaled photos (probe: verdicts
# match FSVG either way, heights within a few %). Detection coordinates are
# converted back to original-image pixels afterwards.
MAX_DETECT_SIDE = 3072
# FSVG multi-stage thresholds.
TILE_MIN_SIDE = 1024
MIN_FACE_CONF = 0.3
MULTI_FACE_CONF_MIN = 0.3   # faces counted for the multiple-person rule
FOOT_VIS_MIN = photo_scale.FOOT_VIS_MIN
FOOT_LMS = photo_scale.FOOT_LMS

# FaceLandmarker mesh indices (478 landmarks: 468 mesh + 10 iris).
IRIS_CENTER_A = 468
IRIS_CENTER_B = 473
FACE_OVAL_TOP = 10
CHIN_CENTER = 152
POSE_NOSE = 0
POSE_HIP_L = 23
POSE_HIP_R = 24

_MODELS = {
    "face_landmarker.task": (
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
        "face_landmarker/float16/1/face_landmarker.task",
        1_000_000,
    ),
    "pose_landmarker_full.task": (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_full/float16/1/pose_landmarker_full.task",
        5_000_000,
    ),
}

_detect_lock = threading.Lock()
_landmarker = None          # FaceLandmarker singleton
_pose_landmarker = None     # PoseLandmarker singleton
_models_failed = False

# In-process LRU: hkey -> (mtime_ns, size, payload). One slideshow folder
# is ~1000 photos, so 2000 entries cover an active session.
_mem_cache: "OrderedDict[str, tuple]" = OrderedDict()
_MEM_MAX = 2000
_mem_lock = threading.Lock()


def _model_dir() -> str:
    base = get_user_data_dir()
    if not base:
        base = os.path.join(tempfile.gettempdir(), "funsync")
    return os.path.join(base, "models")


def _model_path(name: str) -> str:
    return os.path.join(_model_dir(), name)


def _ensure_model(name: str) -> str | None:
    """Return the model file path, downloading it once when missing."""
    path = _model_path(name)
    url, min_size = _MODELS[name]
    if os.path.isfile(path) and os.path.getsize(path) >= min_size:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".download"
    try:
        log.info("downloading MediaPipe model %s", name)
        with urllib.request.urlopen(url, timeout=60) as resp, open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)
        if os.path.getsize(tmp) < min_size:
            os.remove(tmp)
            return None
        os.replace(tmp, path)
        return path
    except Exception:
        log.exception("model download failed: %s", name)
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return None


def _import_mp():
    """Import mediapipe lazily. Returns the module or None."""
    try:
        import mediapipe  # noqa: F401
        return mediapipe
    except Exception:
        return None


def _get_landmarkers():
    """Create (face, pose) landmarkers on first use. None when unavailable."""
    global _landmarker, _pose_landmarker, _models_failed
    if _models_failed:
        return None
    if _landmarker is not None and _pose_landmarker is not None:
        return _landmarker, _pose_landmarker
    mp = _import_mp()
    if mp is None:
        return None
    face_model = _ensure_model("face_landmarker.task")
    pose_model = _ensure_model("pose_landmarker_full.task")
    if face_model is None or pose_model is None:
        _models_failed = True
        return None
    try:
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision
        face_opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=face_model),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=5,
            min_face_detection_confidence=MIN_FACE_CONF,
            min_face_presence_confidence=MIN_FACE_CONF,
            min_tracking_confidence=MIN_FACE_CONF,
        )
        pose_opts = vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=pose_model),
            running_mode=vision.RunningMode.IMAGE,
            num_poses=1,  # FSVG: sole info always from the primary person
            min_pose_detection_confidence=MIN_FACE_CONF,
            min_pose_presence_confidence=MIN_FACE_CONF,
            min_tracking_confidence=MIN_FACE_CONF,
        )
        _landmarker = vision.FaceLandmarker.create_from_options(face_opts)
        _pose_landmarker = vision.PoseLandmarker.create_from_options(pose_opts)
        return _landmarker, _pose_landmarker
    except Exception:
        log.exception("MediaPipe landmarker init failed")
        _models_failed = True
        return None


# --------------------------------------------------------------------------
# image loading

def _load_rgb(path: str):
    """Open an image as RGB ndarray (EXIF-oriented). RGBA is composited
    onto white (FSVG behaviour). Returns (arr, pil_w, pil_h) or None."""
    try:
        from PIL import Image, ImageOps
    except Exception:
        return None
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
    except Exception:
        return None
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    import numpy as np
    arr = np.asarray(img)
    return arr, img.width, img.height


def _downscale(arr, w: int, h: int):
    """Cap the long side at MAX_DETECT_SIDE. Returns (arr, w, h, k) where
    k = det_px / orig_px (divide detection coordinates by k to get orig px)."""
    long_side = max(w, h)
    if long_side <= MAX_DETECT_SIDE:
        return arr, w, h, 1.0
    import numpy as np
    from PIL import Image
    k = MAX_DETECT_SIDE / float(long_side)
    nw, nh = max(1, int(round(w * k))), max(1, int(round(h * k)))
    img = Image.fromarray(arr).resize((nw, nh), Image.LANCZOS)
    return np.asarray(img), nw, nh, k


# --------------------------------------------------------------------------
# detection helpers

def _mp_image(mp, arr):
    import numpy as np
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(arr, dtype=np.uint8))


def _face_from_landmarks(lms, off_x: float, off_y: float, w: int, h: int):
    """Convert one FaceLandmarker result (normalized landmarks) into a face
    dict in detection-pixel coordinates offset by (off_x, off_y)."""
    if len(lms) <= IRIS_CENTER_B:
        return None
    def px(i):
        return lms[i].x * w + off_x

    def py(i):
        return lms[i].y * h + off_y

    ax, ay = px(IRIS_CENTER_A), py(IRIS_CENTER_A)
    bx, by = px(IRIS_CENTER_B), py(IRIS_CENTER_B)
    pupil = math.hypot(ax - bx, ay - by)
    if pupil <= 0:
        return None
    xs = [lm.x * w + off_x for lm in lms]
    ys = [lm.y * h + off_y for lm in lms]
    roll = math.degrees(math.atan2(by - ay, bx - ax))
    if roll > 90:
        roll -= 180
    elif roll < -90:
        roll += 180
    # yaw estimate (FSVG _measure): iris-center horizontal distance vs depth
    # delta; normalized landmark z shares the x scale so this is dimensionless.
    dxn = lms[IRIS_CENTER_B].x - lms[IRIS_CENTER_A].x
    dzn = lms[IRIS_CENTER_B].z - lms[IRIS_CENTER_A].z
    yaw = math.degrees(math.atan2(dzn, dxn)) if (abs(dxn) > 1e-9 or abs(dzn) > 1e-9) else 0.0
    return {
        "pupil_px": pupil,
        "yaw_deg": yaw,
        "eye_x": (ax + bx) / 2.0,
        "eye_y": (ay + by) / 2.0,
        "roll_deg": roll,
        "oval_top_y": py(FACE_OVAL_TOP),
        "chin_y": py(CHIN_CENTER),
        "bbox": (min(xs), min(ys), max(xs), max(ys)),
    }


def _detect_faces(mp, face_lm, arr, x0, y0, x1, y1):
    """FaceLandmarker on an arr subregion; faces come back in arr coords."""
    sub = arr[y0:y1, x0:x1]
    res = face_lm.detect(_mp_image(mp, sub))
    faces = []
    for lms in res.face_landmarks:
        f = _face_from_landmarks(lms, x0, y0, sub.shape[1], sub.shape[0])
        if f is not None:
            faces.append(f)
    return faces


def _dedup_faces(faces):
    """Merge faces detected in overlapping tiles: same person -> keep the
    bigger bbox. Distinct-face count is what drives the multiple rule."""
    faces = sorted(faces, key=lambda f: (f["bbox"][2] - f["bbox"][0]) * (f["bbox"][3] - f["bbox"][1]), reverse=True)
    kept = []
    for f in faces:
        fx0, fy0, fx1, fy1 = f["bbox"]
        fh = max(1.0, fy1 - fy0)
        dup = False
        for k in kept:
            kx0, ky0, kx1, ky1 = k["bbox"]
            cx = abs((fx0 + fx1) / 2 - (kx0 + kx1) / 2)
            cy = abs((fy0 + fy1) / 2 - (ky0 + ky1) / 2)
            kh = max(1.0, ky1 - ky0)
            if cx < max(fh, kh) * 0.5 and cy < max(fh, kh) * 0.5:
                dup = True
                break
        if not dup:
            kept.append(f)
    return kept


def _lm_vis(lm):
    """Landmark visibility as a float, or None when the build leaves it
    unset (mediapipe Tasks marks it Optional). Callers fall back to an
    in-frame check when it is missing."""
    v = getattr(lm, "visibility", None)
    return v if isinstance(v, (int, float)) else None


def _landmark_visible(lm, min_vis):
    if not (0.0 <= lm.x <= 1.0 and 0.0 <= lm.y <= 1.0):
        return False  # extrapolated outside the photo: not really seen
    v = _lm_vis(lm)
    return v is None or v >= min_vis


def _pose_info(pose_lm, arr):
    """PoseLandmarker over the full image (single person, like FSVG).
    Returns {nose_x, nose_y, hip_cy, sole_y, bbox} in detection-px coords,
    or None when no pose is detected. FSVG semantics: sole_y is the max y
    of visible foot landmarks; hip/nose carry no visibility gate because
    they feed the sole-validity checks, not the sole itself."""
    res = pose_lm.detect(_mp_image(_mp_mod, arr))
    if not res.pose_landmarks:
        return None
    lms = res.pose_landmarks[0]
    if len(lms) <= max(FOOT_LMS) or len(lms) <= POSE_NOSE:
        return None
    w = arr.shape[1]
    h = arr.shape[0]
    nose = lms[POSE_NOSE]
    pts = [(lms[i].x * w, lms[i].y * h) for i in range(len(lms)) if _landmark_visible(lms[i], FOOT_VIS_MIN)]
    bbox = None
    if pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bbox = (min(xs), min(ys), max(xs), max(ys))
    sole_y = None
    for i in FOOT_LMS:
        lm = lms[i]
        if _landmark_visible(lm, FOOT_VIS_MIN):
            y = lm.y * h
            if sole_y is None or y > sole_y:
                sole_y = y
    hips = [lms[i].y * h for i in (POSE_HIP_L, POSE_HIP_R) if i < len(lms)]
    return {
        "nose_x": nose.x * w,
        "nose_y": nose.y * h,
        "hip_cy": sum(hips) / len(hips) if hips else None,
        "sole_y": sole_y,
        "bbox": bbox,
    }


def _sole_valid(sole_y, eye_x, eye_y, face_h, nose_x, nose_y, hip_cy, crown_y):
    """FSVG sole-validity gates (server/indexer.py 妥当性1/2/3, MIT):
    (1) the sole must sit below the eyes by at least half a face height;
    (2) the pose nose must belong to the main face (within 2 face heights
    of its eye midpoint — rejects pose matched to another person);
    (3) hip->sole over crown->sole must be 0.35-0.65 (half-body photos
    with pose feet hallucinated down to the frame bottom fail this).
    All coordinates in the same (original) pixel space."""
    if sole_y <= eye_y + 0.5 * face_h:
        return False
    if nose_x is not None and math.hypot(nose_x - eye_x, nose_y - eye_y) > 2.0 * face_h:
        return False
    if crown_y is not None and hip_cy is not None:
        if not 0.35 <= (sole_y - hip_cy) / (sole_y - crown_y) <= 0.65:
            return False
    return True


_mp_mod = None  # set inside detect_photo() so _mp_image has the module


# --------------------------------------------------------------------------
# SQLite cache

def _db_path() -> str:
    base = get_user_data_dir()
    if not base:
        base = os.path.join(tempfile.gettempdir(), "funsync")
    return os.path.join(base, "faces.db")


def _db_connect() -> sqlite3.Connection:
    path = _db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS face_cache ("
        " hkey TEXT PRIMARY KEY, path TEXT, mtime_ns INTEGER, size INTEGER,"
        " ver INTEGER, data TEXT)"
    )
    return conn


def _hkey(path: str) -> str:
    return hashlib.sha1(os.path.abspath(path).encode("utf-8", "surrogateescape")).hexdigest()


def _cache_get(hkey: str, mtime_ns: int, size: int):
    with _mem_lock:
        hit = _mem_cache.get(hkey)
        if hit is not None:
            mt, sz, payload = hit
            if mt == mtime_ns and sz == size and payload.get("_ver") == FACE_DETECT_VERSION:
                _mem_cache.move_to_end(hkey)
                return payload
            del _mem_cache[hkey]
    try:
        conn = _db_connect()
    except OSError:
        return None
    try:
        row = conn.execute(
            "SELECT mtime_ns, size, ver, data FROM face_cache WHERE hkey=?", (hkey,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    mt, sz, ver, data = row
    if mt != mtime_ns or sz != size or ver != FACE_DETECT_VERSION:
        return None
    import json
    try:
        payload = json.loads(data)
    except (TypeError, ValueError):
        return None
    payload["_ver"] = ver
    with _mem_lock:
        _mem_cache[hkey] = (mt, sz, payload)
        while len(_mem_cache) > _MEM_MAX:
            _mem_cache.popitem(last=False)
    return payload


def _cache_put(hkey: str, path: str, mtime_ns: int, size: int, payload: dict) -> None:
    payload = dict(payload)
    payload["_ver"] = FACE_DETECT_VERSION
    with _mem_lock:
        _mem_cache[hkey] = (mtime_ns, size, payload)
        while len(_mem_cache) > _MEM_MAX:
            _mem_cache.popitem(last=False)
    import json
    try:
        conn = _db_connect()
    except OSError:
        return
    try:
        conn.execute(
            "INSERT OR REPLACE INTO face_cache (hkey, path, mtime_ns, size, ver, data)"
            " VALUES (?,?,?,?,?,?)",
            (hkey, os.path.abspath(path), mtime_ns, size, FACE_DETECT_VERSION,
             json.dumps(payload, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------------
# public API

def detect_photo(image_path: str) -> dict:
    """Detect face/pose for one photo and return the life-size payload.

    Returned shapes:
      {"found": false, "available": false}  mediapipe/models unavailable
      {"found": false, "available": true, "method": "none"|"multiple"}
      {"found": true, ...scale fields...}   single-person photo

    Scale fields (when found): w, h (original px), pupil_px, eye_x, eye_y,
    crown_y, sole_y|null, roll_deg, method, mm_per_px, plane_w, plane_h,
    clamped, height_mm|null, anchor ("floor"|"eye").
    """
    global _mp_mod
    t0 = time.monotonic()
    try:
        st = os.stat(image_path)
    except OSError:
        return {"found": False, "available": True, "method": "none"}
    hkey = _hkey(image_path)
    cached = _cache_get(hkey, st.st_mtime_ns, st.st_size)
    if cached is not None:
        payload = {k: v for k, v in cached.items() if k != "_ver"}
        return payload

    loaded = _load_rgb(image_path)
    if loaded is None:
        # decode failed / pillow missing: do not cache, retry next time
        return {"found": False, "available": True, "method": "none"}
    arr, orig_w, orig_h = loaded

    with _detect_lock:
        landmarkers = _get_landmarkers()
        if landmarkers is None:
            return {"found": False, "available": False}
        face_lm, pose_lm = landmarkers
        _mp_mod = _import_mp()
        if _mp_mod is None:
            return {"found": False, "available": False}
        arr, det_w, det_h, k = _downscale(arr, orig_w, orig_h)

        pose = None
        try:
            pose = _pose_info(pose_lm, arr)
        except Exception:
            log.exception("pose detection failed: %s", image_path)

        face, method = _find_single_face(face_lm, arr, pose)
        if face is None:
            payload = {"found": False, "available": True, "method": method or "none"}
            _cache_put(hkey, image_path, st.st_mtime_ns, st.st_size, payload)
            return payload
        if face == "multiple":
            payload = {"found": False, "available": True, "method": "multiple"}
            _cache_put(hkey, image_path, st.st_mtime_ns, st.st_size, payload)
            return payload

    # ---- convert detection px -> original px (divide by downscale k)
    def orig(v):
        return v / k

    pupil_px = orig(face["pupil_px"])
    eye_x = orig(face["eye_x"])
    eye_y = orig(face["eye_y"])
    crown = photo_scale.crown_y(face["oval_top_y"], face["chin_y"])
    crown_y = orig(crown) if crown is not None else None
    roll_deg = round(face["roll_deg"], 1)

    # sole: trusted only when it passes FSVG's sole-validity gates —
    # half-body photos whose pose feet are hallucinated down to the frame
    # bottom stay eye-anchored ("upper body") there, like in FSVG.
    sole_y = None
    if pose is not None and pose["sole_y"] is not None:
        fx0, fy0, fx1, fy1 = face["bbox"]
        face_h = orig(fy1 - fy0)
        cand = orig(pose["sole_y"])
        hip = orig(pose["hip_cy"]) if pose["hip_cy"] is not None else None
        if _sole_valid(cand, eye_x, eye_y, face_h,
                       orig(pose["nose_x"]), orig(pose["nose_y"]), hip, crown_y):
            sole_y = cand

    mmpp = photo_scale.mm_per_px(pupil_px, face.get("yaw_deg", 0.0))
    mmpp, clamped = photo_scale.clamp_mm_per_px(orig_w, orig_h, mmpp)
    plane = photo_scale.plane_size_m(orig_w, orig_h, mmpp)
    h_mm = photo_scale.height_mm(crown_y, sole_y, mmpp)

    if sole_y is not None and h_mm is not None:
        anchor = "floor"
    else:
        anchor = "eye"

    payload = {
        "found": True,
        "available": True,
        "method": method,
        "w": orig_w,
        "h": orig_h,
        "pupil_px": round(pupil_px, 2),
        "eye_x": round(eye_x, 1),
        "eye_y": round(eye_y, 1),
        "crown_y": round(crown_y, 1) if crown_y is not None else None,
        "sole_y": round(sole_y, 1) if sole_y is not None else None,
        "roll_deg": roll_deg,
        "mm_per_px": round(mmpp, 6) if mmpp else None,
        "plane_w": round(plane[0], 4) if plane else None,
        "plane_h": round(plane[1], 4) if plane else None,
        "clamped": bool(clamped),
        "height_mm": round(h_mm, 0) if h_mm is not None else None,
        "anchor": anchor,
    }
    _cache_put(hkey, image_path, st.st_mtime_ns, st.st_size, payload)
    log.info("life-size detect %s: %s anchor=%s in %.2fs",
             os.path.basename(image_path), method, anchor, time.monotonic() - t0)
    return payload


def _find_single_face(face_lm, arr, pose):
    """FSVG multi-stage face search. Returns (face|'multiple'|None, method).

    Stages: full -> top-50% -> top-30% -> 3x3 tiles (big images only)
    -> pose-person crop. A stage that yields >=2 distinct faces marks the
    photo as multiple-person (project policy: life-size is single-person only).
    """
    h, w = arr.shape[0], arr.shape[1]

    stages = [
        ("full", 0, 0, w, h),
        ("top50", 0, 0, w, max(1, h // 2)),
        ("top30", 0, 0, w, max(1, int(h * 0.3))),
    ]
    for name, x0, y0, x1, y1 in stages:
        faces = _detect_faces(_mp_mod, face_lm, arr, x0, y0, x1, y1)
        faces = _dedup_faces(faces)
        if len(faces) >= 2:
            return "multiple", name
        if len(faces) == 1:
            return faces[0], name

    if max(w, h) >= TILE_MIN_SIDE:
        faces = []
        for ty in range(3):
            for tx in range(3):
                x0 = tx * w // 3
                x1 = (tx + 1) * w // 3 if tx < 2 else w
                y0 = ty * h // 3
                y1 = (ty + 1) * h // 3 if ty < 2 else h
                faces.extend(_detect_faces(_mp_mod, face_lm, arr, x0, y0, x1, y1))
        faces = _dedup_faces(faces)
        if len(faces) >= 2:
            return "multiple", "tile3x3"
        if len(faces) == 1:
            return faces[0], "tile3x3"

    if pose is not None and pose["bbox"] is not None:
        bx0, by0, bx1, by1 = pose["bbox"]
        mx = (bx1 - bx0) * 0.05
        my = (by1 - by0) * 0.05
        x0, y0 = max(0, int(bx0 - mx)), max(0, int(by0 - my))
        x1, y1 = min(w, int(bx1 + mx)), min(h, int(by1 + my))
        if x1 > x0 and y1 > y0:
            faces = _dedup_faces(_detect_faces(_mp_mod, face_lm, arr, x0, y0, x1, y1))
            if len(faces) >= 2:
                return "multiple", "posecrop"
            if len(faces) == 1:
                return faces[0], "posecrop"

    return None, None
