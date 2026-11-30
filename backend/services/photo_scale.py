"""Life-size (1:1) photo scaling math for the VR slideshow.

Ported from FullScale VR Photo Gallery (FSVG, MIT-licensed,
https://github.com/electrist9/fullscalevrphotogallery) `server/scale.py`.
Pure functions only — no I/O, no MediaPipe. The detection service
(photo_faces.py) feeds pupil distances and landmark coordinates in, the
route turns the results into a JSON payload for the VR client.

Core idea: MediaPipe FaceLandmarker gives the two iris centers in photo
pixels. Their distance (`pupil_px`) corresponds to a real-world interpupillary
distance (IPD, ~63 mm by default). From that, 1 photo pixel = `mm_per_px`
millimeters, and the photo can be displayed at true physical size.
"""

import math

# FSVG defaults.
IPD_DEFAULT_MM = 63.0          # assumed real interpupillary distance
MAX_YAW_DEG = 60.0             # beyond this the cos() correction is unreliable
MIN_PLANE_M = 0.3              # smallest life-size plane (very close-ups)
MAX_PLANE_M = 3.0              # largest life-size plane (whole-room limits)

# Crown estimate: the face oval's top landmark plus this fraction of the
# face height (top-of-oval -> chin) extrapolates the top of the head.
CROWN_FACTOR = 0.25

# Foot landmarks used for the sole line (MediaPipe Pose):
# 27/28 ankles, 29/30 heels, 31/32 big-toe tips.
FOOT_LMS = (27, 28, 29, 30, 31, 32)
FOOT_VIS_MIN = 0.5             # minimum landmark visibility to trust a foot


def corrected_pupil_px(pupil_px, yaw_deg: float = 0.0):
    """Iris-center pixel distance corrected for head yaw.

    Returns None for missing/invalid input or when the head is turned
    further than MAX_YAW_DEG (the correction diverges there).
    """
    if not pupil_px or pupil_px <= 0:
        return None
    if yaw_deg is None or abs(yaw_deg) > MAX_YAW_DEG:
        return None
    return float(pupil_px) / math.cos(math.radians(float(yaw_deg)))


def mm_per_px(pupil_px, yaw_deg: float = 0.0, ipd_mm: float = IPD_DEFAULT_MM):
    """Millimeters per photo pixel, or None when no valid measurement."""
    px = corrected_pupil_px(pupil_px, yaw_deg)
    if px is None or px <= 0 or ipd_mm <= 0:
        return None
    return float(ipd_mm) / px


def clamp_mm_per_px(w_px: float, h_px: float, mmpp):
    """Clamp mm/px so the life-size plane's long side stays in
    [MIN_PLANE_M, MAX_PLANE_M]. Returns (mmpp, clamped_flag)."""
    if mmpp is None or mmpp <= 0 or w_px <= 0 or h_px <= 0:
        return mmpp, False
    max_px = max(float(w_px), float(h_px))
    span_m = max_px * mmpp / 1000.0
    if span_m < MIN_PLANE_M:
        return MIN_PLANE_M * 1000.0 / max_px, True
    if span_m > MAX_PLANE_M:
        return MAX_PLANE_M * 1000.0 / max_px, True
    return mmpp, False


def plane_size_m(w_px: float, h_px: float, mmpp):
    """Life-size plane size in meters for a w_px x h_px photo."""
    if mmpp is None or mmpp <= 0 or w_px <= 0 or h_px <= 0:
        return None
    return (float(w_px) * mmpp / 1000.0, float(h_px) * mmpp / 1000.0)


def crown_y(oval_top_y: float, chin_y: float):
    """Top-of-head y (photo px) extrapolated above the face oval."""
    if oval_top_y is None or chin_y is None:
        return None
    face_h = float(chin_y) - float(oval_top_y)
    if face_h <= 0:
        return None
    return float(oval_top_y) - face_h * CROWN_FACTOR


def height_mm(crown_y_px, sole_y_px, mmpp):
    """Estimated person height in millimeters (crown -> sole), or None
    when any input is missing or the result is not positive."""
    if crown_y_px is None or sole_y_px is None or mmpp is None or mmpp <= 0:
        return None
    span_px = float(sole_y_px) - float(crown_y_px)
    if span_px <= 0:
        return None
    return span_px * float(mmpp)
