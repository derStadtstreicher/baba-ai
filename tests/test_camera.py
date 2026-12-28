"""PanTracker on synthetic pans of a textured panorama with known homographies and hard cuts."""
import cv2
import numpy as np
import pytest

from baba_stats.camera import (CutDetector, PanTracker, central_frame, default_mask, rereference, to_image,
                               to_ref, track)


def panorama(w=4000, h=1600, seed=0):
    rng = np.random.default_rng(seed)
    # large bright and dark areas (walls, windows, floor) plus fine texture
    low = cv2.resize(rng.integers(0, 256, (h // 300, w // 300, 3), dtype=np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    fine = cv2.resize(rng.integers(-40, 40, (h // 8, w // 8, 3)).astype(np.int16), (w, h), interpolation=cv2.INTER_LINEAR)
    img = np.clip(low.astype(np.int16) + fine, 0, 255).astype(np.uint8)
    for _ in range(3000):
        x, y, r = rng.integers(0, w), rng.integers(0, h), int(rng.integers(4, 30))
        c = tuple(int(v) for v in rng.integers(0, 256, 3))
        if rng.random() < 0.5:
            cv2.rectangle(img, (int(x), int(y)), (int(x) + r, int(y) + r), c, -1)
        else:
            cv2.circle(img, (int(x), int(y)), r, c, -1)
    return img


PANO = panorama()


def view(x, y, zoom, size):
    """Homography panorama -> frame: frame shows the panorama from (x, y) at this zoom."""
    return np.array([[zoom, 0, -x * zoom], [0, zoom, -y * zoom], [0, 0, 1.0]])


def render(G, size):
    return cv2.warpPerspective(PANO, G, size, flags=cv2.INTER_LINEAR)


def error(H, H_true, size):
    w, h = size
    pts = np.array([[x, y] for x in np.linspace(0, w, 5) for y in np.linspace(0, h, 5)])
    return float(np.abs(to_ref(H, pts) - to_ref(H_true, pts)).max())


def run(views, size, fps):
    Gs = [view(*v, size) for v in views]
    Hs, ok, cuts, sz, _ = track((render(G, size) for G in Gs), len(Gs), fps)
    truth = [Gs[0] @ np.linalg.inv(G) for G in Gs]
    return Hs, ok, cuts, sz, truth


def pan_with_cut(size, frames, cut_at, cut_to, speed):
    """Pan right with a slow zoom, then a hard cut back to a seen view and on panning.

    The texture is much busier than a hall, so pans are slow (a pan of a few pixels per
    frame changes its thumbnail as much as a whip pan in the video)."""
    views = [(200 + speed * k, 300, 1.0 + 0.001 * k) for k in range(frames)]
    x, y, z = views[cut_to]
    return views[:cut_at] + [(x + speed * k, y, z) for k in range(frames - cut_at)]


def test_pan_720p25_with_cut():
    size = (1280, 720)
    views = pan_with_cut(size, 60, 40, 5, speed=4)
    Hs, ok, cuts, sz, truth = run(views, size, 25.0)
    assert sz == size and len(Hs) == len(views) and ok.all()
    assert cuts == [[40, True]]                     # relocalised at once against a keyframe
    assert max(error(H, T, size) for H, T in zip(Hs, truth)) < 2.0


def test_pan_1080p59_interpolated_with_cut():
    size = (1920, 1080)
    views = pan_with_cut(size, 61, 37, 3, speed=3)
    Hs, ok, cuts, sz, truth = run(views, size, 59.94)
    assert len(Hs) == len(views) and ok.all()       # one row per source frame, odd ones interpolated
    assert cuts == [[37, True]]                     # a cut on an odd frame is matched, not interpolated
    assert max(error(H, T, size) for H, T in zip(Hs, truth)) < 2.0


def test_cut_to_unseen_view_is_not_chained():
    size = (1280, 720)
    views = [(200 + 3 * k, 300, 1.0) for k in range(10)] + [(2400 + 3 * k, 700, 1.0) for k in range(5)]
    Hs, ok, cuts, sz, truth = run(views, size, 25.0)
    assert ok[:10].all() and not ok[10:].any()
    assert cuts == [[10, False]]


def test_relocalise_when_the_view_returns():
    size = (1280, 720)
    views = ([(200 + 3 * k, 300, 1.0) for k in range(10)] + [(2400, 700, 1.0)] * 3
             + [(250 + 3 * k, 310, 1.0) for k in range(5)])
    Hs, ok, cuts, sz, truth = run(views, size, 25.0)
    assert not ok[10:13].any() and ok[13:].all()
    assert len(cuts) == 2 and cuts[1] == [13, True]
    assert max(error(Hs[k], truth[k], size) for k in range(13, 18)) < 2.0


def test_cut_detector():
    size = (1280, 720)
    d = CutDetector()
    pans = [d(render(view(200 + 3 * k, 300, 1.0, size), size)) for k in range(20)]
    assert not any(pans)
    assert d(render(view(2400, 900, 1.0, size), size))


def test_default_mask_unchanged_for_1080():
    m = default_mask(720, 1280)
    assert (m[612:, :320] == 0).all() and m[:612].all() and m[:, 320:].all()
    assert default_mask(1080, 1920, []).all()


def test_mask_scaled_to_work_width():
    t = PanTracker((1080, 1920, 3))
    assert t.mask.shape == (360, 640)
    assert PanTracker((720, 1280, 3)).mask.shape == (360, 640)


def test_to_image_inverts_to_ref():
    H = np.array([[1.1, 0.02, 30], [0.01, 0.95, -12], [1e-5, 2e-5, 1]])
    p = np.array([[100.0, 200.0], [1500, 900]])
    assert to_image(H, to_ref(H, p)) == pytest.approx(p)


def test_rereference_to_central_frame():
    size = (1280, 720)
    views = [(200 + 20 * k, 300, 1.0) for k in range(41)]
    Hs, ok, cuts, sz, truth = run(views, size, 25.0)
    ref = central_frame(Hs, ok, size)
    assert abs(ref - 20) <= 2
    R = rereference(Hs, ref)
    assert R[ref] == pytest.approx(np.eye(3), abs=1e-9)
    for k in (0, 40):                               # the same panorama point in both references
        p = to_ref(Hs[k], [[100, 100]])
        assert to_ref(R[k], [[100, 100]]) == pytest.approx(to_image(Hs[ref], p), abs=1e-6)


def test_new_keyframe_when_the_near_ones_stop_matching():
    # the hall looks different after a break: keyframes no longer match, the previous frame does
    size = (1280, 720)
    t = PanTracker((720, 1280, 3))
    frames = [render(view(200 + 3 * k, 300, 1.0, size), size) for k in range(3)]
    t.update(frames[0])
    t.update(frames[1])
    n_keys = len(t.keys)
    match = t._match
    t._match = lambda a, b: match(a, b) if b[1] is t.prev[1] else (None, 0)
    t.update(frames[2])
    assert t.ok and len(t.keys) == n_keys + 1 and t.last_key == n_keys


PANO2 = panorama(seed=1)


def test_moved_camera_starts_a_new_setup_and_finds_the_old_one_again():
    # frames 0-9 view PANO, then the camera is moved (another panorama: no keyframe matches) for
    # 20 frames, then it is put back and sees PANO again
    size, fps = (1280, 720), 25.0
    first = [view(200 + 3 * k, 300, 1.0, size) for k in range(10)]
    moved = [view(600 + 3 * k, 500, 1.0, size) for k in range(20)]
    back = [view(230 + 3 * k, 300, 1.0, size) for k in range(5)]
    frames = ([render(G, size) for G in first] + [cv2.warpPerspective(PANO2, G, size) for G in moved]
              + [render(G, size) for G in back])
    Hs, ok, cuts, sz, setup = track(iter(frames), len(frames), fps, new_setup_s=0.4)
    assert setup[:10].tolist() == [0] * 10 and setup[10:30].tolist() == [1] * 20 and setup[30:].tolist() == [0] * 5
    assert ok.all()
    assert cuts == [[10, False], [30, True]]
    truth2 = [moved[0] @ np.linalg.inv(G) for G in moved]           # setup 1: reference = its first frame
    assert max(error(Hs[10 + k], truth2[k], size) for k in range(20)) < 2.0
    truth0 = [first[0] @ np.linalg.inv(G) for G in back]
    assert max(error(Hs[30 + k], truth0[k], size) for k in range(5)) < 2.0


def test_short_loss_is_no_new_setup():
    size = (1280, 720)
    views = [(200 + 3 * k, 300, 1.0) for k in range(10)] + [(2400 + 3 * k, 700, 1.0) for k in range(5)]
    Gs = [view(*v, size) for v in views]
    Hs, ok, cuts, sz, setup = track((render(G, size) for G in Gs), len(Gs), 25.0)
    assert not setup.any() and not ok[10:].any()
