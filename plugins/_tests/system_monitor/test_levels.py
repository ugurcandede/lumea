"""levels.py: the pure maths from a reading to a colour."""

from plugins.system_monitor import levels as L


def test_range_key():
    assert L.range_key("gpu", "busiest") == "gpu"
    assert L.range_key("cpu", "average") == "average"
    assert L.range_key("cpu", "busiest") == "busiest"


def test_core_usage():
    prev = [(100, 200, 50), (0, 0, 0)]
    cur = [(150, 300, 50), (0, 100, 100)]          # core 0: idle 50 of 100 -> 0.5; core 1: idle 0 of 200 -> 1.0
    assert L.core_usage(prev, cur) == [0.5, 1.0]


def test_core_usage_without_time_passing_is_zero():
    s = [(10, 20, 30)]
    assert L.core_usage(s, s) == [0.0]


def test_core_usage_is_clamped():
    assert L.core_usage([(0, 0, 0)], [(150, 100, 0)]) == [0.0]   # idle > total: a counter quirk


def test_cpu_value():
    assert L.cpu_value([0.1, 0.5, 0.3], "average") == 30.0
    assert L.cpu_value([0.1, 0.5, 0.3], "busiest") == 50.0


def test_level():
    assert L.level(40, 40, 85) == 0.0
    assert L.level(85, 40, 85) == 1.0
    assert L.level(62.5, 40, 85) == 0.5
    assert L.level(10, 40, 85) == 0.0 and L.level(99, 40, 85) == 1.0


def test_gradient():
    stops = L.DEFAULT_COLORS
    assert L.gradient(0.0, stops) == (0, 255, 0)
    assert L.gradient(0.5, stops) == (255, 204, 0)
    assert L.gradient(1.0, stops) == (255, 0, 0)
    assert L.gradient(0.25, stops) == (128, 230, 0)


def test_move_limit_keeps_the_gap():
    span = L.SPANS["gpu"]
    assert L.move_limit((40, 85), "low", 50, span) == (50, 85)
    assert L.move_limit((40, 85), "low", 84, span) == (84, 89)
    assert L.move_limit((40, 85), "high", 41, span) == (36, 41)
    assert L.move_limit((40, 85), "low", 200, span) == (105, 110)
    assert L.move_limit((40, 85), "high", 0, span) == (20, 25)


def test_defaults_fit_their_spans():
    for key, (lo, hi) in L.DEFAULT_LIMITS.items():
        s_lo, s_hi = L.SPANS[key]
        assert s_lo <= lo and hi <= s_hi and hi - lo >= L.LIMIT_GAP


def test_zone():
    assert L.BLENDS == ("smooth", "zones")
    assert L.zone(39.9, 40, 85) == 0
    assert L.zone(40, 40, 85) == 1
    assert L.zone(85, 40, 85) == 1
    assert L.zone(85.1, 40, 85) == 2
