import numpy as np

from eval.scoreboard import align_board


def test_pinned_seed_overrides_emissions():
    # emissions favour state 1 from t=2 on; a seed at t=3 pins state 0 there
    states = [(0, 0), (2, 0), (2, 3)]
    E = np.zeros((6, 3))
    E[:2, 0] = 1
    E[2:, 1] = 5
    E[5, 2] = 20
    assert align_board.viterbi(E).tolist() == [0, 0, 1, 1, 1, 2]
    pinned = align_board.pin(E, states, {3: (0, 0)})
    assert align_board.viterbi(pinned).tolist() == [0, 0, 0, 0, 1, 2]


def test_partial_seed():
    # [2, None]: A shows 2, B unreadable; both states with A = 2 stay allowed
    states = [(0, 0), (2, 0), (2, 3), (4, 3)]
    E = np.zeros((4, 4))
    pinned = align_board.pin(E, states, {1: (2, None)})
    assert pinned[1].tolist() == [-1e6, 0, 0, -1e6]
    assert set(align_board.slot_digits((2, None))) == {"At", "Au"}


def test_slot_left_out(monkeypatch):
    monkeypatch.setattr(align_board, "SLOTS", {"Au": 8, "Bt": 120, "Bu": 145})
    assert align_board.slot_digits((37, 31)) == {"Au": 7, "Bt": 3, "Bu": 1}
