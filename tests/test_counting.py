"""Regression checks for the crossing rule. Run with:  python tests/test_counting.py"""
import os
import sys
import threading
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.detector import Engine

LINE, BAND = 200.0, 12.0          # side A = above 188, side B = below 212
CFG = {"invert": True,            # entering means moving UP the picture
       "cooldown": 1.0,
       "confirm": 2}


def counter():
    e = Engine.__new__(Engine)     # no camera, no database
    e.tracks, e.events = {}, deque(maxlen=1000)
    e.lock = threading.Lock()
    e.n_in = e.n_out = e.peak = 0
    e.initial = 0
    e.track_inside = True
    e.batch_id = None
    return e


def play(e, positions, fps=6.0):
    """Walk one person (id 1) through the frame, one detection per frame."""
    now = 0.0
    for v in positions:
        Engine._update_track(e, 1, v, LINE, BAND, now, CFG)
        now += 1 / fps
    return now


def count(e):
    return e.n_in, e.n_out


def test_clean_round_trip():
    e = counter()
    play(e, [320, 290, 260, 230, 205, 180, 150, 120, 90,          # in
             120, 150, 180, 205, 230, 260, 290, 320])            # out
    assert count(e) == (1, 1), count(e)


def test_jitter_of_a_stationary_person_is_not_a_crossing():
    e = counter()
    play(e, [180 if i % 2 else 220 for i in range(40)])
    assert count(e) == (0, 0), count(e)


def test_person_first_seen_past_the_line_is_not_invented_as_an_entry():
    e = counter()
    play(e, [180, 160, 140, 120, 150, 180, 210, 240, 270, 300])
    assert count(e) == (0, 1), count(e)


def test_crossing_blocked_by_cooldown_is_counted_later_not_lost():
    e = counter()
    play(e, [240, 220, 200, 180, 160, 150, 170, 195, 220, 245, 260, 270], fps=6.0)
    assert count(e) == (1, 1), count(e)


def test_single_frame_blip_across_the_line_is_ignored():
    e = counter()
    play(e, [300, 295, 290, 150, 292, 288, 285])   # one impossible frame
    assert count(e) == (0, 0), count(e)


def test_confirm_one_counts_immediately():
    e = counter()
    cfg = {**CFG, "confirm": 1}
    now = 0.0
    for v in [300, 290, 150, 140]:
        Engine._update_track(e, 1, v, LINE, BAND, now, cfg)
        now += 1 / 6
    assert count(e) == (1, 0), count(e)


def test_two_people_do_not_share_a_record():
    e = counter()
    for tid, path in ((1, [320, 290, 250, 180, 150, 120]), (2, [320, 300, 260, 190, 160, 130])):
        for k, v in enumerate(path):
            Engine._update_track(e, tid, v, LINE, BAND, k / 6, CFG)
    assert count(e) == (2, 0), count(e)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\n{len(fns)} crossing tests passed.")
