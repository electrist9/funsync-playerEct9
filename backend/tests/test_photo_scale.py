"""Tests for services/photo_scale.py — the life-size scaling math (pure functions)."""

import math

from services import photo_scale as ps


# --- corrected_pupil_px -------------------------------------------------------

def test_pupil_passthrough_no_yaw():
    assert ps.corrected_pupil_px(21.0) == 21.0
    assert ps.corrected_pupil_px(21.0, 0.0) == 21.0


def test_pupil_yaw_correction():
    # cos(60°) = 0.5 -> corrected distance doubles.
    assert math.isclose(ps.corrected_pupil_px(30.0, 60.0), 60.0, rel_tol=1e-9)


def test_pupil_invalid_inputs():
    assert ps.corrected_pupil_px(None) is None
    assert ps.corrected_pupil_px(0) is None
    assert ps.corrected_pupil_px(-5) is None
    # Beyond MAX_YAW_DEG the correction diverges.
    assert ps.corrected_pupil_px(21.0, 61.0) is None
    assert ps.corrected_pupil_px(21.0, -61.0) is None
    assert ps.corrected_pupil_px(21.0, None) is None


# --- mm_per_px ----------------------------------------------------------------

def test_mm_per_px_default_ipd():
    # 63 mm IPD over a 21 px pupil span -> 3 mm per photo pixel.
    assert ps.mm_per_px(21.0) == 3.0


def test_mm_per_px_custom_ipd_and_yaw():
    assert ps.mm_per_px(30.0, 0.0, 60.0) == 2.0
    # yaw 60° doubles the corrected span, halving mm/px.
    assert math.isclose(ps.mm_per_px(30.0, 60.0, 60.0), 1.0, rel_tol=1e-9)


def test_mm_per_px_invalid():
    assert ps.mm_per_px(None) is None
    assert ps.mm_per_px(0) is None
    assert ps.mm_per_px(21.0, 0.0, 0) is None


# --- clamp_mm_per_px ----------------------------------------------------------

def test_clamp_within_range():
    # 1000 px long side * 2 mm/px = 2 m: inside [0.3, 3.0].
    mmpp, clamped = ps.clamp_mm_per_px(1000, 500, 2.0)
    assert mmpp == 2.0
    assert clamped is False


def test_clamp_bumps_small_to_min():
    # 100 px * 0.5 mm/px = 5 cm < 0.3 m -> min plane size.
    mmpp, clamped = ps.clamp_mm_per_px(100, 100, 0.5)
    assert math.isclose(mmpp, 3.0, rel_tol=1e-9)
    assert clamped is True


def test_clamp_caps_large_to_max():
    # 1000 px * 5 mm/px = 5 m > 3 m -> max plane size.
    mmpp, clamped = ps.clamp_mm_per_px(1000, 2000, 5.0)
    assert math.isclose(mmpp, 1.5, rel_tol=1e-9)
    assert clamped is True


def test_clamp_passthrough_on_invalid():
    assert ps.clamp_mm_per_px(100, 100, None) == (None, False)
    assert ps.clamp_mm_per_px(0, 100, 2.0) == (2.0, False)
    assert ps.clamp_mm_per_px(100, 100, -1) == (-1, False)


# --- plane_size_m -------------------------------------------------------------

def test_plane_size_m():
    w, h = ps.plane_size_m(1000, 500, 2.0)
    assert math.isclose(w, 2.0)
    assert math.isclose(h, 1.0)


def test_plane_size_m_invalid():
    assert ps.plane_size_m(1000, 500, None) is None
    assert ps.plane_size_m(0, 500, 2.0) is None
    assert ps.plane_size_m(1000, 500, 0) is None


# --- crown_y ------------------------------------------------------------------

def test_crown_y_extrapolates_above_oval():
    # face height 100 px -> crown 25 px above the oval top.
    assert ps.crown_y(100.0, 200.0) == 75.0


def test_crown_y_invalid():
    assert ps.crown_y(None, 200.0) is None
    assert ps.crown_y(100.0, None) is None
    assert ps.crown_y(200.0, 100.0) is None  # chin above oval top
    assert ps.crown_y(100.0, 100.0) is None


# --- height_mm ----------------------------------------------------------------

def test_height_mm_full_body():
    # crown px 75 -> sole px 975 at 2 mm/px = 1.80 m.
    assert ps.height_mm(75, 975, 2.0) == 1800.0


def test_height_mm_invalid():
    assert ps.height_mm(None, 975, 2.0) is None
    assert ps.height_mm(75, None, 2.0) is None
    assert ps.height_mm(75, 975, None) is None
    assert ps.height_mm(75, 975, 0) is None
    assert ps.height_mm(975, 75, 2.0) is None  # sole above crown
