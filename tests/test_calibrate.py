import numpy as np
import pytest
import yaml

from baba_stats.calibrate import (Camera, camera_from_hall, cameras_from_hall, hall_setups, nearest_candidates,
                                  pan_setup, save_refined)

HALL = """# a comment that stays
camera:
  params: [1000.0, 0.0, -12.0, 2.5, 0.0, 0.05, 0.0]
  principal_point: [960.0, 540.0]
hoops: []
# floor points
floor_points: []
"""


def test_save_refined_keeps_the_fitted_camera_and_replaces_an_earlier_refit(tmp_path):
    p = tmp_path / "hall.yaml"
    p.write_text(HALL)
    old = camera_from_hall(yaml.safe_load(HALL))
    assert np.allclose(camera_from_hall(yaml.safe_load(HALL), refined=True).p, old.p)     # nothing refined yet
    for f in (1100.0, 1200.0):
        save_refined(p, Camera([f, 0.1, -13.0, 3.0, 0.1, 0.09, -0.04], [960.0, 540.0]), ["refit for a test"])
    text = p.read_text()
    assert text.count("camera_refined:") == 1 and "# a comment that stays" in text and "# floor points" in text
    hall = yaml.safe_load(text)
    assert np.allclose(camera_from_hall(hall).p, [1200.0, 0.1, -13.0, 3.0, 0.1, 0.09, -0.04])
    assert np.allclose(camera_from_hall(hall, refined=False).p, old.p)
    assert hall["floor_points"] == [] and hall["hoops"] == []


def test_nearest_candidates_for_hand_marked_game_hoops():
    cands = [dict(ref=np.array(r, float)) for r in ((159, 220), (425, 202), (1512, 198), (1811, 209))]
    assert nearest_candidates(cands, [[1800, 215], [170, 210]]) == [0, 3]      # left one first
    with pytest.raises(ValueError):
        nearest_candidates(cands, [[150, 220], [170, 220]])                    # both on one candidate


SETUPS = HALL + """camera_mask: [[0.0, 0.9, 0.2, 1.0]]
setups:
- ref_frame: 5000
  camera:
    params: [1500.0, 1.0, -14.0, 3.0, 0.0, 0.1, 0.0]
    principal_point: [960.0, 540.0]
  hoops: [{name: left, side: -1, ref: [100.0, 300.0], rim_width: 40.0}]
"""


def test_hall_setups_and_a_refit_of_the_second_setup(tmp_path):
    hall = yaml.safe_load(SETUPS)
    first, second = hall_setups(hall)
    assert first is hall and second["camera_mask"] == hall["camera_mask"]       # hall-level keys shared
    assert second["hoops"][0]["ref"] == [100.0, 300.0] and "floor_points" not in second
    p = tmp_path / "hall.yaml"
    p.write_text(SETUPS)
    cam = Camera([1550.0, 1.1, -14.2, 3.1, 0.0, 0.1, 0.0], [960.0, 540.0])
    save_refined(p, Camera([1100.0, 0.1, -13.0, 3.0, 0.1, 0.09, -0.04], [960.0, 540.0]), ["setup 0"])
    save_refined(p, cam, setup=1)
    text = p.read_text()
    assert "# a comment that stays" in text and text.count("setups:") == 1
    cams = cameras_from_hall(yaml.safe_load(text))
    assert np.allclose(cams[0].p[0], 1100.0) and np.allclose(cams[1].p, cam.p)
    assert np.allclose(cameras_from_hall(yaml.safe_load(text), refined=False)[1].p[0], 1500.0)


def test_pan_setup_of_old_files_is_zero():
    assert pan_setup({"ok": np.ones(4, bool)}).tolist() == [0, 0, 0, 0]
    assert pan_setup({"ok": np.ones(3, bool), "setup": np.array([0, 1, 1], np.int16)}).tolist() == [0, 1, 1]
