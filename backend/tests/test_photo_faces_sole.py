"""Unit tests for the FSVG sole-validity gates (photo_faces._sole_valid).

Ported semantics from FullScale VR Photo Gallery `server/indexer.py`
(妥当性1/2/3, MIT-licensed): a pose sole_y only makes a photo "full body"
when it sits below the eyes, belongs to the main face, and respects
plausible hip/crown anatomy. Half-body photos with feet hallucinated at
the frame bottom must fall back to the eye anchor.
"""

import math

from services.photo_faces import _sole_valid

# Shared geometry: face ~300 px tall, eye midpoint (500, 400),
# crown (top of head) at y=200.
EYE_X, EYE_Y = 500.0, 400.0
FACE_H = 300.0
CROWN = 200.0
NOSE_X, NOSE_Y = 500.0, 320.0


def _valid(sole_y, hip_y=700.0, nose=(NOSE_X, NOSE_Y), crown=CROWN):
    return _sole_valid(sole_y, EYE_X, EYE_Y, FACE_H,
                       nose[0], nose[1], hip_y, crown)


def test_sole_just_below_eyes_rejected():
    # Gate 1: sole must be at least 0.5 * face_h below the eye line.
    assert not _valid(EYE_Y + 0.5 * FACE_H)  # exactly on the threshold
    assert not _valid(EYE_Y + 0.4 * FACE_H)


def test_plausible_full_body_accepted():
    # ratio (1000-700)/(1000-200) = 0.375 in [0.35, 0.65]
    assert _valid(1000.0)


def test_pose_belonging_to_other_face_rejected():
    # Gate 2: pose nose more than 2 face heights from the face's eyes.
    far_nose = (EYE_X + 2.5 * FACE_H, NOSE_Y)
    assert not _valid(1000.0, nose=far_nose)


def test_extrapolated_feet_in_half_body_rejected():
    # Gate 3: hips just above the frame-bottom sole -> ratio ~0.06 -> reject.
    assert not _valid(1000.0, hip_y=950.0)


def test_hip_ratio_too_large_rejected():
    # ratio (1000-100)/(1000-200) = 1.125 -> impossible anatomy.
    assert not _valid(1000.0, hip_y=100.0)


def test_sole_below_image_height_can_be_accepted():
    # FSVG accepts extrapolated feet (its frame bound check is a no-op)
    # as long as the anatomy ratio holds — e.g. sole_y 6294 > image H.
    # ratio (6294-3900)/(6294-500) ~= 0.413 -> accept.
    assert _valid(6294.0, hip_y=3900.0, crown=500.0, nose=(500.0, 700.0))


def test_missing_hip_or_crown_skips_ratio_gate():
    assert _valid(1000.0, hip_y=None)
    assert _valid(1000.0, crown=None)
