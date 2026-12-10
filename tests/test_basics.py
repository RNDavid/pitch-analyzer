import json

import numpy as np
import pytest

from pitch_analyzer.analysis import classify_view, joint_angle, line_angle_between
from pitch_analyzer.checks import DEFAULT_GUIDES, CheckResult, evaluate, load_guides
from pitch_analyzer.cli import parse_height
from pitch_analyzer.landmarks import L_KNEE, R_KNEE, L_WRIST, R_WRIST, Sides
from pitch_analyzer.smoothing import fill_gaps, median_filter


def test_joint_angle_right_angle():
    a, b, c = np.array([1.0, 0, 0]), np.zeros(3), np.array([0, 1.0, 0])
    assert joint_angle(a, b, c) == pytest.approx(90)


def test_line_angle_ignores_direction():
    u, v = np.array([1.0, 0, 0]), np.array([-1.0, 0, 0.1])
    assert line_angle_between(u, v) == pytest.approx(5.71, abs=0.05)


def test_camera_view():
    assert classify_view(np.array([1.0, 0, 0])) == "side"
    assert classify_view(np.array([0.1, 0, 0.99])) == "behind"
    assert classify_view(np.array([0.1, 0, -0.99])) == "front"
    assert classify_view(np.array([0.6, 0, 0.6])) == "angled"


def test_sides_mirror():
    r, l = Sides("R"), Sides("L")
    assert r.t_wrist == R_WRIST and l.t_wrist == L_WRIST
    assert r.f_knee == L_KNEE and l.f_knee == R_KNEE


def test_fill_gaps_and_median():
    x = np.array([0.0, np.nan, 2.0, 3.0, 100.0, 5.0, 6.0])
    filled = fill_gaps(x)
    assert filled[1] == pytest.approx(1.0)
    assert median_filter(filled, 3)[4] == pytest.approx(5.0)  # spike removed


@pytest.mark.parametrize("s,inches", [
    ("66", 66), ("5ft6", 66), ("5'6", 66), ("5-6", 66), ("5ft", 60), ("167.64cm", 66),
])
def test_parse_height(s, inches):
    assert parse_height(s) == pytest.approx(inches, abs=0.01)


def test_check_status():
    g = next(g for g in DEFAULT_GUIDES if g.key == "front_knee")
    assert CheckResult(g, 45).status == "ok"
    assert CheckResult(g, 20).status == "outside"


def test_low_confidence_for_angle():
    results = evaluate({"stride_pct_height": 80}, {"arm_slot": 40}, camera_view="behind")
    by_key = {r.guide.key: r for r in results}
    assert by_key["stride_pct_height"].low_confidence
    assert not by_key["arm_slot"].low_confidence


def test_guides_override(tmp_path):
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"stride_pct_height": {"low": 70}, "arm_slot": {"show": False}}))
    guides = {g.key: g for g in load_guides(p)}
    assert guides["stride_pct_height"].low == 70
    assert not guides["arm_slot"].show
    p.write_text(json.dumps({"nope": {}}))
    with pytest.raises(ValueError):
        load_guides(p)
