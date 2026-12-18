"""Pure maths from a reading to a colour. No Qt, no ctypes, no state.

A reading (GPU degrees or CPU percent) becomes a level 0..1 between the source's
low and high limit, and the level a colour along three stops: cool, middle, hot.
"""

SOURCES = ("gpu", "cpu")
MEASURES = ("average", "busiest")             # CPU usage: the mean of the cores, or the busiest one
BLENDS = ("smooth", "zones")                  # a gradient across the range, or one colour per zone
REFRESH_S = (0.5, 1, 2, 5)
DEFAULT_REFRESH = 2
DEFAULT_COLORS = ((0, 255, 0), (255, 204, 0), (255, 0, 0))   # cool, middle, hot (Music's Meter defaults)

# Per range key (see range_key): the range bar's ends, and the default limits.
SPANS = {"gpu": (20, 110), "average": (0, 100), "busiest": (0, 100)}
DEFAULT_LIMITS = {"gpu": (40, 85), "average": (5, 60), "busiest": (30, 100)}
LIMIT_GAP = 5


def range_key(source, measure):
    """Which limits apply: the GPU's, or the CPU measure's."""
    return "gpu" if source == "gpu" else measure


def core_usage(prev, cur):
    """Each core's usage 0..1 between two samples of (idle, kernel, user) times.
    Kernel time includes idle time."""
    usages = []
    for (i0, k0, u0), (i1, k1, u1) in zip(prev, cur):
        total = (k1 - k0) + (u1 - u0)
        usages.append(min(1.0, max(0.0, 1 - (i1 - i0) / total)) if total > 0 else 0.0)
    return usages


def cpu_value(usages, measure):
    """Percent 0..100: the mean of the cores, or the busiest one."""
    return 100 * (max(usages) if measure == "busiest" else sum(usages) / len(usages))


def level(value, low, high):
    """Where ``value`` sits between the limits, 0..1."""
    return min(1.0, max(0.0, (value - low) / (high - low)))


def zone(value, low, high):
    """Zones: 0 below the low limit, 1 inside the range (limits included), 2 above it."""
    return 0 if value < low else 2 if value > high else 1


def gradient(level, stops):
    """The colour at ``level`` (0..1) along three (r, g, b) stops: 0, 0.5, 1."""
    t = 2 * level
    i = min(int(t), 1)
    return tuple(round(a + (b - a) * (t - i)) for a, b in zip(stops[i], stops[i + 1]))


def move_limit(limits, which, value, span):
    """The limits with ``which`` ("low" or "high") moved to ``value``, kept inside
    ``span``; the other one moves along if it has to, so high stays at least
    LIMIT_GAP above low."""
    s_lo, s_hi = span
    value = min(s_hi, max(s_lo, value))
    low, high = limits
    if which == "low":
        low = min(value, s_hi - LIMIT_GAP)
        high = max(high, low + LIMIT_GAP)
    else:
        high = max(value, s_lo + LIMIT_GAP)
        low = min(low, high - LIMIT_GAP)
    return low, high
