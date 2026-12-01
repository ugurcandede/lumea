"""Turns audio into one colour per tick. Pure maths over numpy, no I/O.

The light follows how loud the music is right now compared with the last few
seconds of it: the weighted loudness of the bands is ranked against its own
last _RANK_TICKS ticks (0: the quietest moment lately, 1: the loudest). That
rank goes through three controls, in this order, each acting at once (nothing
chases a target), the same in every mode:

- Gain: the music up or down by the same factor either way, at most
  _GAIN_FACTOR (+20: x1.2, -20: /1.2) -- so more or less of it gets past
  the limits;
- Dynamics: the ups and downs exaggerated around the middle, so the loud
  moments stand further out (in Spectrum it pulls the colours apart instead);
- the limits (low, high): below the low limit the light is dark, above the
  high one it is full -- they cut off the parts of the music to ignore.

The light rises at once (a beat is a tick or two) and falls back smoothly.

Because it is a rank, a quiet and a loud track, a verse and a chorus, read the
same. Steady noise -- hiss, room tone: a flat spectrum (_NOISE_FLATNESS) for
about a second -- and silence stay dark. Low / Mid / High weigh how much each
band counts, relative to the strongest (all at 50 is all at 100). Spectrum's
colour comes from each band against its own recent peak, so the settings above
only change how bright it is; Dynamics parts its colours.
"""

import colorsys
import math
from collections import deque

import numpy as np

MODES = ("pulse", "spectrum", "beat", "flow", "meter")
BANDS = ("low", "mid", "high")
WINDOW = 2048                     # samples analysed per tick at 48 kHz (~43 ms); scaled
                                  # with the rate so 96 / 192 kHz keep the same Hz per bin
_BANDS = ((20, 250), (250, 2000), (2000, 8000))   # Hz, in BANDS order
_SILENCE = 1e-4                   # RMS below this is treated as no audio
_ATTACK = 0.6                     # per-tick rise toward a higher level (1 = instant)
_RELEASE = 0.8                    # per-tick fall-off once a level drops (bars, Spectrum's colour)
_LIGHT_RELEASE = 0.65             # ... and the light's: quick, so it is dark again between beats
_PEAK_FALL = 0.1                  # dB per tick a band's peak slides down (~3 dB/s)
_FLAT_HZ = (100, 8000)            # where spectral flatness is measured
_FLAT_SMOOTH = 0.03               # per-tick EMA of flatness (~1 s): a hi-hat is flat for a frame
_NOISE_FLATNESS = 0.25            # smoothed flatness above this is noise (music ~0.04, pink 0.33)
_MIN_PEAK_DB = -75                # Spectrum's colour window never hangs from lower than this (dBFS)
_DARK_DB = -85                    # nothing below this counts
_RANK_TICKS = 150                 # the loudness is ranked against this many heard ticks (~5 s)
_GAIN_RANGE = (-20, 20)           # Gain, in percent, in steps of ...
GAIN_STEP = 5                     # ... this, ...
_GAIN_FACTOR = 1.2                # ... where the ends scale the light by this, up or down
_LIMIT_GAP = 5                    # the high limit stays at least this far above the low one
_COLOUR_DB = 24                   # Spectrum: the window its colour is read in
_SPREAD = 2                       # Dynamics 100 spreads the music this many times further from the middle
_KICK_BAND = (30, 150)            # Hz watched for beats
_KICK_WINDOW = 1024               # newest samples the kick is read from: shorter = less lag
_BEAT_HISTORY = 45                # ticks of kick flux the beat threshold adapts to (~1.5 s)
_BEAT_GAP = 6                     # min ticks between beats (~200 ms at 33 ms/tick)
_BEAT_K = 1.25                    # std devs the kick flux must rise above its mean to count
# Beat look: each beat jumps _BEAT_STRIDE presets ahead (coprime with the 12
# presets, so all are visited, and neighbours in the default palette are far apart
# on the hue wheel), flashes to full and settles at _BEAT_REST. A slow-ish fade
# reads better over BLE, which skips frames.
_BEAT_STRIDE = 5
_BEAT_FADE = 0.85
_BEAT_REST = 0.45
_FLOW_BASE = 0.3                  # Flow's dim drift, less as the low limit rises
# The spectrum view: BAR_COUNTS bars per band, log-spaced within it (so the band
# boundaries fall between bars), from _BAR_LOW Hz. Shown with a +3 dB/octave
# tilt, so pink noise reads flat, in a fixed _BAR_RANGE_DB window under the
# loudest bar's (sliding) peak; per-bin levels, so darker than the bands'.
BAR_COUNTS = (8, 8, 6)
_BAR_LOW = 30
_BAR_RANGE_DB = 40
_BAR_MIN_PEAK_DB = -75
_BAR_DARK_DB = -95
_SEPARATE_GAMMA = 8               # Spectrum: exponent on each band's share of the top at dynamics 100
AUTO_TICKS = 240                  # ticks Auto listens for (~8 s)
_AUTO_MIN_WEIGHT = 40             # Auto leans the mix, never mutes a band
_AUTO_SATURATION = 0.65           # Spectrum: Auto's dynamics makes the colour at least this saturated
_AUTO_SWING = 0.25                # others: ... and the light swing at least this much (std dev)
DEFAULT_GAIN = 0                  # percent, see _GAIN_RANGE
DEFAULT_BANDS = (100, 100, 100)   # 1-100 per band
DEFAULT_DYNAMICS = 0              # 0-100, see _light and _separate: 0 is the music as heard
DEFAULT_LIMITS = (10, 90)         # 0-100: the rank below which it is dark, above which full
DEFAULT_METER_COLORS = ((0, 255, 0), (255, 204, 0), (255, 0, 0))   # Meter: quiet, middle, peak
_METER_KNEE = 0.5                 # Meter: place at which the light is fully bright (darker below)
_METER_CURVE = 2                  # Meter: its place to this power, so the peak colour is kept for the peaks


class Engine:
    """Turns successive sample chunks into a colour for the chosen mode.

    All rates are per tick, so call `step` at a steady interval. The settings --
    ``gain`` (-20..20 %), ``bands`` (1-100 each, BANDS order), ``dynamics``
    (0-100), ``limits`` ([low, high], 0-100) and ``meter_colors`` -- may change
    between steps; see the module docstring. After each step: ``bars`` (the
    spectrum view, 0..1 per bar), ``rank`` (how loud now against the last few
    seconds, 0..1), ``shaped`` (the rank after Gain and Dynamics, 0..1: where the
    level bar marks it against the limits), ``light`` (where the light stands
    between the limits, 0..1), ``shown`` (the light as shown: in Meter its place on
    the curve, else ``light``), ``meter_pos`` (Meter's place), ``beat`` (a beat this tick) and
    ``band_db`` (the bands' dBFS, None when silent or noise) with
    ``colour_levels``, for Auto.
    """

    def __init__(self, rate, gain=DEFAULT_GAIN, bands=DEFAULT_BANDS, dynamics=DEFAULT_DYNAMICS,
                 limits=DEFAULT_LIMITS):
        self.gain = gain
        self.bands = list(bands)
        self.dynamics = dynamics
        self.limits = list(limits)
        self.meter_colors = list(DEFAULT_METER_COLORS)
        self.meter_pos = 0.0
        self.beat = False                    # a beat this tick (any mode)
        self.rank = 0.0                      # how loud now against the last few seconds
        self.shaped = 0.0                    # ... after Gain and Dynamics, 0..1
        self.shown = 0.0                     # the light this tick (0..1)
        self.light = 0.0                     # ... before Meter's curve: between the limits
        self.bars = np.zeros(sum(BAR_COUNTS))
        self.band_db = None
        scale = max(1, round(rate / 48000))
        n, kick_n = WINDOW * scale, _KICK_WINDOW * scale
        self._buf = np.zeros(n, dtype=np.float32)
        self._empty = 0                      # consecutive reads with no samples
        self._window = np.hanning(n).astype(np.float32)
        # Band magnitudes -> RMS in full-scale units (Parseval over the band's
        # bins): a full-scale sine reads -3 dBFS whatever the band's width.
        self._norm = n * float(np.sqrt(np.mean(self._window ** 2)))
        freqs = np.fft.rfftfreq(n, 1 / rate)
        self._masks = [(freqs >= lo) & (freqs < hi) for lo, hi in _BANDS]
        self._flat_mask = (freqs >= _FLAT_HZ[0]) & (freqs < _FLAT_HZ[1])
        self._flat = None                    # smoothed spectral flatness
        self._freqs = freqs
        self._bar_bins, self._bar_centres, self._bar_tilt = _bars(freqs)
        kick_freqs = np.fft.rfftfreq(kick_n, 1 / rate)
        self._kick = (kick_freqs >= _KICK_BAND[0]) & (kick_freqs < _KICK_BAND[1])
        self._kick_window = np.hanning(kick_n).astype(np.float32)
        self._peaks = [-math.inf] * len(_BANDS)   # sliding max of each band's dB: Spectrum's colour window
        self._colours = [0.0] * len(_BANDS)  # each band in that window, smoothed
        self._loudness = deque(maxlen=_RANK_TICKS)   # the weighted loudness of the last heard ticks
        self._level = 0.0                    # the light, risen at once and fallen back smoothly
        self._plain = 0.0                    # ... the same without Dynamics: Spectrum's brightness
        self._bar_peak = float(_BAR_MIN_PEAK_DB)
        self._prev_kick = None
        self._flux = deque(maxlen=_BEAT_HISTORY)
        self._since_beat = _BEAT_GAP
        self._flash = 0.0
        self._beat_index = 0
        self._hue = 0.0

    @property
    def colour_levels(self):
        """Each band in Spectrum's colour window, 0..1, before weights (for Auto)."""
        return list(self._colours)

    def step(self, samples, mode, base, palette):
        """(r, g, b) for this tick. ``base`` is the picker's (r, g, b);
        ``palette`` is a list of (r, g, b) that Beat steps through."""
        weights = self._weights()
        beat = self.beat = self._analyse(samples)
        if self.band_db is None:
            self.rank = 0.0
        else:
            loud = _loudness(self.band_db, weights)
            self._loudness.append(loud)
            self.rank = _rank(loud, self._loudness)
        self.shaped = min(1.0, max(0.0, _shaped(self.rank, self.gain, self.dynamics)))
        level = self.light = self._level = _follow(self._level, _light(self.rank, self.limits, self.gain,
                                                                       self.dynamics))
        self._plain = _follow(self._plain, _light(self.rank, self.limits, self.gain, 0))
        if mode == "meter":
            # Like a VU meter: the colour says how loud, from quiet to peak; it
            # fades out only near silence. Curved, so the peak colour is kept for
            # the peaks.
            level = self.meter_pos = level ** _METER_CURVE
        self.shown = level
        if mode == "pulse":
            return _scale(base, level)
        if mode == "meter":
            return _scale(gradient(level, self.meter_colors), min(1.0, level / _METER_KNEE))
        if mode == "spectrum":
            # Brightness from the light, colour from each band's own window, so
            # only Dynamics (pulling them apart) changes the colours.
            c = _separate([w * v for w, v in zip(weights, self._colours)], self.dynamics)
            peak = max(c)
            return (0, 0, 0) if peak <= 0 else tuple(round(255 * self._plain * v / peak) for v in c)
        if mode == "beat":
            if beat:
                self._beat_index = (self._beat_index + _BEAT_STRIDE) % len(palette)
                self._flash = 1.0
            else:
                self._flash *= _BEAT_FADE
            # The flash-and-settle look, as bright as the music reads: at the
            # lowest settings only a beat that also lifts the level shows.
            return _scale(palette[self._beat_index], level * max(self._flash, _BEAT_REST))
        # flow: the hue turns faster the louder the music, over a dim drift that
        # the low limit fades too (cutting the quiet parts cuts the drift)
        self._hue = (self._hue + 0.002 + 0.03 * level) % 1.0
        drift = _FLOW_BASE * (1 - self.limits[0] / 100)
        r, g, b = colorsys.hsv_to_rgb(self._hue, 1.0, drift + (1 - drift) * level)
        return round(r * 255), round(g * 255), round(b * 255)

    def _weights(self):
        top = max(self.bands)
        return [b / top for b in self.bands]

    def _analyse(self, samples):
        # Slide the newest samples into the window. A tick can land between two
        # audio packets and read nothing, so only a run of empty reads (playback
        # stopped) clears the window and lets the lights fade out.
        fresh = len(samples) > 0
        if fresh:
            self._buf = np.concatenate((self._buf, samples))[-len(self._buf):]
            self._empty = 0
        else:
            self._empty += 1
            if self._empty >= 3:
                self._buf[:] = 0
        silent = float(np.sqrt(np.mean(self._buf ** 2))) < _SILENCE
        power = np.abs(np.fft.rfft(self._buf * self._window)) ** 2
        if not silent:
            q = power[self._flat_mask] + 1e-30
            flat = float(np.exp(np.mean(np.log(q))) / np.mean(q))
            self._flat = flat if self._flat is None else self._flat + (flat - self._flat) * _FLAT_SMOOTH
        noise = self._flat is not None and self._flat > _NOISE_FLATNESS

        dbs = []
        for i, m in enumerate(self._masks):
            cx = 0.0
            if not (silent or noise):
                rms = math.sqrt(2 * float(np.sum(power[m]))) / self._norm
                db = 20 * math.log10(max(rms, 1e-9))
                dbs.append(db)
                peak = self._peaks[i] = max(self._peaks[i] - _PEAK_FALL, db, _MIN_PEAK_DB)
                lo = max(peak - _COLOUR_DB, _DARK_DB)
                cx = min(1.0, max(0.0, (db - lo) / (peak - lo)))
            self._colours[i] = _smooth(self._colours[i], cx)
        self.band_db = dbs or None
        self._update_bars(power, silent)

        # Beat: a jump in kick-band energy (spectral flux) well above its recent
        # spread -- adapts to tracks with a constant bassline, unlike a raw level.
        self._since_beat += 1
        if not fresh or silent or noise:
            return False
        # Own short window over the newest audio: the main window's taper all but
        # hides a kick that just landed.
        kick = np.abs(np.fft.rfft(self._buf[-len(self._kick_window):] * self._kick_window))[self._kick]
        flux = 0.0 if self._prev_kick is None else float(np.sum(np.maximum(kick - self._prev_kick, 0)))
        self._prev_kick = kick
        history = self._flux
        beat = False
        if len(history) >= 10:
            threshold = float(np.mean(history)) + _BEAT_K * float(np.std(history))
            beat = flux > threshold and self._since_beat >= _BEAT_GAP
        history.append(flux)
        if beat:
            self._since_beat = 0
        return beat

    def _update_bars(self, power, silent):
        self._bar_peak = max(self._bar_peak - _PEAK_FALL, _BAR_MIN_PEAK_DB)
        x = np.zeros(len(self.bars))
        if not silent:
            # Mean power per bin (a density), so wide and narrow bars compare.
            # A bar narrower than a bin (the lowest ones, more so at high sample
            # rates) reads between its neighbouring bins instead.
            density = np.array([np.mean(power[b]) if b is not None else np.interp(c, self._freqs, power)
                                for b, c in zip(self._bar_bins, self._bar_centres)]) * 2 / self._norm ** 2
            db = 10 * np.log10(np.maximum(density, 1e-20)) + self._bar_tilt
            self._bar_peak = max(self._bar_peak, float(db.max()))
            lo = max(self._bar_peak - _BAR_RANGE_DB, _BAR_DARK_DB)
            x = np.clip((db - lo) / (self._bar_peak - lo), 0, 1)
        # Same attack / release as the bands, so the view moves like the lights.
        rise = x > self.bars
        self.bars = np.where(rise, self.bars + (x - self.bars) * _ATTACK, np.maximum(x, self.bars * _RELEASE))


def _loudness(band_db, weights):
    """The bands' weighted loudness in dB (weights relative, so they mix, not gain)."""
    power = sum(w * 10 ** (max(d, _DARK_DB) / 10) for w, d in zip(weights, band_db))
    return 10 * math.log10(power / sum(weights) + 1e-20)


def _rank(value, history):
    """Where ``value`` sits among ``history`` (which holds it): 0 the quietest, 1 the
    loudest (both reachable, so a high limit of 100 still lets the loudest through);
    ties sit in their middle, so a steady sound sits at 0.5."""
    h = np.fromiter(history, dtype=float)
    if len(h) < 2:
        return 0.5
    below, same = np.sum(h < value), np.sum(h == value)
    return float((below + (same - 1) / 2) / (len(h) - 1))


def _shaped(rank, gain, dynamics):
    """A ``rank`` scaled by the gain (the same factor up as down, log-spaced: +20
    is x_GAIN_FACTOR, -20 is /_GAIN_FACTOR), then spread around the middle by the
    dynamics. Not clamped."""
    r = rank * _GAIN_FACTOR ** (gain / _GAIN_RANGE[1])
    return 0.5 + (r - 0.5) * (1 + _SPREAD * dynamics / 100)


def _light(rank, limits, gain, dynamics):
    """The light for a ``rank``: _shaped, then dark below the low limit and full
    above the high."""
    r = _shaped(rank, gain, dynamics)
    low, high = limits[0] / 100, limits[1] / 100
    return min(1.0, max(0.0, (r - low) / max(high - low, 1e-9)))


def _follow(level, x):
    """The light towards ``x``: up at once, down by _LIGHT_RELEASE a tick."""
    return x if x > level else max(x, level * _LIGHT_RELEASE)


def _smooth(level, x):
    """A level's attack / release towards ``x``."""
    return level + (x - level) * _ATTACK if x > level else max(x, level * _RELEASE)


def _bars(freqs):
    """Per spectrum bar: its FFT bin indices (None when it is narrower than a
    bin and holds none), its centre in Hz and its tilt in dB."""
    edges = []
    for (lo, hi), n in zip(_BANDS, BAR_COUNTS):
        lo = max(lo, _BAR_LOW)
        edges.extend(np.geomspace(lo, hi, n + 1)[:-1])
    edges.append(_BANDS[-1][1])
    bins, centres, tilt = [], [], []
    for lo, hi in zip(edges, edges[1:]):
        idx = np.flatnonzero((freqs >= lo) & (freqs < hi))
        centre = math.sqrt(lo * hi)
        bins.append(idx if len(idx) else None)
        centres.append(centre)
        tilt.append(3 * math.log2(centre / 1000))
    return bins, centres, np.array(tilt)


def _separate(levels, dynamics):
    """Raise each level's share of the top to a power (1 at dynamics 0, up to
    _SEPARATE_GAMMA at 100): the leading band keeps its level, close ones fall
    away from it, so bass and mids that move together still read as two colours."""
    top = max(levels)
    if top <= 0:
        return list(levels)
    g = 1 + (_SEPARATE_GAMMA - 1) * dynamics / 100
    return [top * (v / top) ** g for v in levels]


def gradient(level, stops):
    """The colour at ``level`` (0..1) along three (r, g, b) stops: 0, 0.5, 1."""
    t = 2 * level
    i = min(int(t), 1)
    return tuple(round(a + (b - a) * (t - i)) for a, b in zip(stops[i], stops[i + 1]))


def auto_settings(history, mode, gain, limits):
    """(gain, [low, mid, high], dynamics) for what Auto heard in ``mode``, or None
    when it was mostly silence or hiss. ``history`` is one (Engine.band_db,
    Engine.colour_levels) per tick; ``gain`` and ``limits`` are the current ones,
    which Auto keeps (they are taste).

    The band whose loudness moves most from tick to tick (the one carrying the
    rhythm) gets 100, the others in proportion, never under _AUTO_MIN_WEIGHT.
    Dynamics is the lowest that makes what was heard look lively under the new
    weights: in Spectrum a colour at least _AUTO_SATURATION saturated on average,
    in the other modes the light (Meter: its place) swinging at least _AUTO_SWING.
    """
    heard = [(db, cl) for db, cl in history if db is not None]
    if len(heard) < len(history) / 2:
        return None
    db = np.maximum(np.array([d for d, _ in heard]), _DARK_DB)   # an empty band stays flat, not noisy
    move = np.std(np.diff(db, axis=0), axis=0)
    top = float(move.max())
    weights = [100] * 3 if top == 0 else [max(_AUTO_MIN_WEIGHT, round(100 * m / top)) for m in move]
    w = [b / 100 for b in weights]

    if mode == "spectrum":
        lit = [[wi * c for wi, c in zip(w, cl)] for _, cl in heard if max(cl) > 0.2]
        for dynamics in range(0, 101, 5):
            sats = [1 - min(c) / max(c) for c in (_separate(y, dynamics) for y in lit) if max(c) > 0]
            if not sats or np.mean(sats) >= _AUTO_SATURATION:
                break
        return gain, weights, dynamics
    loud, ranks = deque(maxlen=_RANK_TICKS), []
    for d, _ in heard:
        loud.append(_loudness(d, w))
        ranks.append(_rank(loud[-1], loud))
    for dynamics in range(0, 101, 5):
        level, out = 0.0, []
        for r in ranks:                       # the light as it would be
            level = _follow(level, _light(r, limits, gain, dynamics))
            out.append(level ** _METER_CURVE if mode == "meter" else level)
        if np.std(out[len(out) // 4:]) >= _AUTO_SWING:
            break
    return gain, weights, dynamics


def _scale(rgb, factor):
    return tuple(round(c * factor) for c in rgb)
