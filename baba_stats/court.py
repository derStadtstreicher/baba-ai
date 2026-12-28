"""FIBA court model in metres.

Court coordinates: origin at the centre, x along the length (-14..14, the left hoop in the
reference view at negative x), y across (-7.5..7.5).
"""
import numpy as np

LENGTH, WIDTH = 28.0, 15.0
HOOP_FROM_END = 1.575           # hoop centre to the inner edge of the end line
HOOP_X = LENGTH / 2 - HOOP_FROM_END
THREE_RADIUS = 6.75
THREE_CORNER_Y = 6.60           # straight part of the 3-point line, 0.9 m from the sideline
FT_LINE_X = LENGTH / 2 - 5.80   # free-throw line, 5.8 m from the end line
LANE_HALF = 2.45


def hoop(side):
    """Hoop centre (projected on the floor) for side -1 (left) or +1 (right)."""
    return np.array([side * HOOP_X, 0.0])


CORNER_X = HOOP_X - np.sqrt(THREE_RADIUS ** 2 - THREE_CORNER_Y ** 2)   # where arc and straight line meet


def three_margin(pos, side):
    """Signed distance in metres behind (+) or inside (-) the 3-point line of hoop `side`."""
    x, y = pos
    if side * x > CORNER_X:                 # between end line and the start of the arc
        return abs(y) - THREE_CORNER_Y
    return float(np.hypot(x - side * HOOP_X, y)) - THREE_RADIUS


def is_three(pos, side):
    """True if a release point (x, y) in metres is behind the 3-point line of hoop `side`."""
    return three_margin(pos, side) > 0


def ft_distance(pos, side):
    """Distance in metres from the centre of the free-throw line of hoop `side`."""
    return float(np.hypot(pos[0] - side * FT_LINE_X, pos[1]))


def court_lines(step=0.1):
    """Polylines (list of (N, 2) arrays) of the main basketball lines, for drawing."""
    L, W = LENGTH / 2, WIDTH / 2
    lines = [np.array([[-L, -W], [L, -W], [L, W], [-L, W], [-L, -W]]), np.array([[0, -W], [0, W]])]
    t = np.linspace(0, 2 * np.pi, 60)
    lines.append(np.column_stack([1.8 * np.cos(t), 1.8 * np.sin(t)]))
    for s in (-1, 1):
        lines.append(np.array([[s * L, -LANE_HALF], [s * FT_LINE_X, -LANE_HALF],
                               [s * FT_LINE_X, LANE_HALF], [s * L, LANE_HALF]]))
        a = np.arcsin(THREE_CORNER_Y / THREE_RADIUS)
        t = np.linspace(-a, a, 60)
        arc = np.column_stack([s * (HOOP_X - THREE_RADIUS * np.cos(t)), THREE_RADIUS * np.sin(t)])
        lines.append(np.vstack([[s * L, -THREE_CORNER_Y], arc, [s * L, THREE_CORNER_Y]]))
    return lines
