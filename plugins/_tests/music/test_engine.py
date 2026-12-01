"""engine.py: what each mode and each control does to the light, on synthetic music."""

import time
from functools import lru_cache

import numpy as np
import pytest

import signals
from conftest import PALETTE, TICK, WARM, WHITE, bright, chunks, render, saturation
from plugins.music import engine

MODES = engine.MODES
DYNAMICS = (0, 50, 100)
LIMITS = engine.DEFAULT_LIMITS


@lru_cache(maxsize=None)
def song(dur=20, bpm=120, gain_db=0, rate=48000):
    return signals.song(dur, bpm, gain_db, rate)


def level_of(r, mode):
    """The one number a mode's look is about: how far up it is."""
    return r.pos[WARM:] if mode == "meter" else bright(r.rgb[WARM:])


# ---- output is always a valid colour -------------------------------------------------------------

@pytest.mark.parametrize("mode", MODES)
def test_frames_are_valid_rgb(mode):
    r = render(song(), mode)
    assert r.rgb.shape[1] == 3
    assert np.all((r.rgb >= 0) & (r.rgb <= 255))
    assert np.all(r.rgb == np.round(r.rgb))
    assert bright(r.rgb[WARM:]).max() > 0.5, "music lights the strip"


# ---- Gain: the light, up or down by a percentage, every mode ---------------------------------------

GAINS = (-20, -10, 0, 10, 20)


@pytest.mark.parametrize("mode", MODES)
def test_gain_raises_and_lowers_the_light(mode):
    means = [level_of(render(song(), mode, gain=g), mode).mean() for g in GAINS]
    assert np.all(np.diff(means) > 0.005), f"each step shows: {np.round(means, 3)}"
    assert means[-1] - means[0] >= (0.04 if mode == "beat" else 0.08), np.round(means, 3)


@pytest.mark.parametrize("rank, gain, light", [
    (0.5, 0, 0.5), (0.5, 20, 0.5 * 1.2), (0.5, -20, 0.5 / 1.2),     # the same factor up and down
    (0.5, 10, 0.5 * 1.2 ** 0.5), (0.5, -10, 0.5 / 1.2 ** 0.5),
    (0.9, 20, 1.0),                                                 # full stays full
])
def test_gain_scales_the_music_by_the_same_factor_up_and_down(rank, gain, light):
    assert engine._light(rank, [0, 100], gain, 0) == pytest.approx(light)


def test_gain_moves_the_music_across_the_limits():
    """Gain comes before the limits: it decides how much of the music gets past them."""
    assert engine._light(0.8, [90, 100], 0, 0) == 0
    assert engine._light(0.8, [90, 100], 20, 0) == pytest.approx(0.6)     # 0.96 is past 0.9
    assert engine._light(0.95, [90, 100], -20, 0) == 0                     # 0.79 is not


def test_dynamics_spreads_the_music_around_the_middle():
    assert engine._light(0.75, [0, 100], 0, 100) == pytest.approx(1.0)     # 0.5 + 0.25 x 3
    assert engine._light(0.25, [0, 100], 0, 100) == pytest.approx(0.0)
    assert engine._light(0.5, [0, 100], 0, 100) == pytest.approx(0.5)


@pytest.mark.parametrize("mode", ["pulse", "meter"])
def test_gain_and_dynamics_work_at_narrow_limits(mode):
    """The case from the strip: limits 95-100, only the loudest moments pass."""
    def mean(**kw):
        return level_of(render(song(), mode, limits=(95, 100), **kw), mode).mean()
    assert mean(gain=20) - mean(gain=-20) >= 0.05, (mean(gain=-20), mean(gain=20))
    assert mean(dynamics=100) - mean(dynamics=0) >= 0.02, (mean(dynamics=0), mean(dynamics=100))


def test_a_one_tick_peak_flashes_full():
    """The light rises at once to a peak (it falls back smoothly)."""
    e = engine.Engine(48000, limits=(95, 100), dynamics=0)
    x = song(5, 124)
    peaks = [e.step(c, "pulse", WHITE, PALETTE) for c in chunks(x)]
    assert max(max(p) for p in peaks[WARM:]) >= 250


@pytest.mark.parametrize("mode", MODES)
def test_limits_on_the_loudest_part_are_dark_but_for_strong_beats(mode):
    """The limits on the loudest part, the least gain: nearly dark, flashing on the kicks."""
    r = render(song(20, 124), mode, limits=(80, 95))
    b = bright(r.rgb[WARM:])
    # Spectrum's brightness has no Dynamics spread pulling its lows down: a touch lighter.
    # Spectrum has no Dynamics spread pulling its lows down, Flow a faint drift: a touch lighter.
    assert np.median(b) <= (0.15 if mode in ("spectrum", "flow") else 0.08), f"dark most of the time: median {np.median(b):.2f}"
    assert b.max() >= 0.5, f"but it flashes: max {b.max():.2f}"
    t = (np.arange(len(r.rgb)) + 1) * TICK / 48000
    flashes = t[WARM:][b > 0.3]
    kicks = np.arange(0, 20, 60 / 124)
    on_kick = [np.any((f >= kicks) & (f <= kicks + 0.2)) for f in flashes]
    assert np.mean(on_kick) >= 0.7, f"on the beat: {np.mean(on_kick):.0%} of {len(flashes)} flashes"


@pytest.mark.parametrize("dynamics", DYNAMICS)
def test_gain_leaves_spectrum_colour_alone(dynamics):
    """Where both light, the least and the most gain show the same colour."""
    low, high = (render(song(), "spectrum", gain=g, dynamics=dynamics).rgb[WARM:] for g in (-20, 20))
    both = (bright(low) > 0.15) & (bright(high) > 0.15)
    assert both.sum() > 20
    unit = lambda rgb: rgb[both] / rgb[both].max(axis=1, keepdims=True)
    assert np.abs(unit(low) - unit(high)).max() <= 0.05


# ---- Dynamics: exaggerates the ups and downs without moving the level -------------------------

@pytest.mark.parametrize("mode", ["pulse", "flow", "meter"])      # Beat's swing is its flashes
@pytest.mark.parametrize("limits", [(10, 90), (25, 75)])
def test_dynamics_widens_the_swing(mode, limits):
    """More of the music reaches the limits' ends: darker lows, fuller peaks."""
    stds = [level_of(render(song(), mode, limits=limits, dynamics=c), mode).std() for c in DYNAMICS]
    assert stds[1] > stds[0] and stds[-1] - stds[0] >= 0.03, f"the swing grows: {np.round(stds, 3)}"


@pytest.mark.parametrize("limits", [(30, 95), (5, 70)])
def test_dynamics_separates_spectrum_colours(limits):
    runs = [render(song(), "spectrum", limits=limits, dynamics=c).rgb[WARM:] for c in DYNAMICS]
    sats = [saturation(x).mean() for x in runs]
    assert np.all(np.diff(sats) > 0) and sats[-1] - sats[0] >= 0.1, np.round(sats, 2)
    assert np.allclose(bright(runs[0]), bright(runs[-1]), atol=0.01), "brightness isn't Dynamics'"


# ---- Low / Mid / High ---------------------------------------------------------------------------

def test_weights_are_relative_to_the_strongest():
    a = render(song(), "pulse", bands=(50, 50, 50)).rgb
    b = render(song(), "pulse", bands=(100, 100, 100)).rgb
    assert np.array_equal(a, b)


def test_lowering_low_makes_pulse_follow_the_bass_less():
    bass = signals.bassline(20) + signals.kick(20)
    mix = song() + 0.5 * signals.vocal(20)
    corr = []
    for low in (100, 40, 1):
        r = bright(render(mix, "pulse", bands=(low, 100, 100)).rgb[WARM:])
        env = np.array([np.sqrt(np.mean(c ** 2)) for c in chunks(bass)])[WARM:]
        corr.append(np.corrcoef(r, env)[0, 1])
    assert corr[0] > corr[1] >= corr[2] - 0.02, np.round(corr, 2)


def test_lowering_low_takes_red_out_of_spectrum():
    shares = []
    for low in (100, 40, 1):
        rgb = render(song(), "spectrum", bands=(low, 100, 100)).rgb[WARM:]
        shares.append(np.mean(rgb[:, 0] / np.maximum(rgb.sum(axis=1), 1)))
    assert shares[0] > shares[1] > shares[2], np.round(shares, 2)


# ---- adapting to the track ---------------------------------------------------------------------

@pytest.mark.parametrize("mode", MODES)
def test_same_look_at_any_playback_level(mode):
    loud = level_of(render(song(), mode), mode).mean()
    quiet = level_of(render(song(gain_db=-25), mode), mode).mean()
    assert abs(loud - quiet) <= 0.05


@pytest.mark.parametrize("rate", [44100, 96000])
def test_sample_rate_doesnt_change_the_look(rate):
    ref = bright(render(song(), "pulse").rgb[WARM:]).mean()
    other = bright(render(song(rate=rate), "pulse", rate=rate, tick=rate // 30).rgb[WARM:]).mean()
    assert abs(ref - other) <= 0.05


# ---- silence and noise -------------------------------------------------------------------------

NOISES = {
    "silence": lambda: np.zeros(48000 * 4),
    "hiss -75": lambda: signals.white(4, -75),
    "pink -60": lambda: signals.pink(6, -60),
}


@pytest.mark.parametrize("noise", list(NOISES))
@pytest.mark.parametrize("mode", MODES)
def test_silence_and_hiss_stay_dark(noise, mode):
    rgb = render(NOISES[noise](), mode, gain=20, limits=(0, 5)).rgb[WARM:]
    limit = 0.31 if mode == "flow" else 0.0              # Flow keeps a dim drift by design
    assert bright(rgb).max() <= limit


def test_lights_fade_out_when_playback_stops():
    e = engine.Engine(48000)
    for c in chunks(song(5)):
        e.step(c, "pulse", WHITE, PALETTE)
    for _ in range(30):                                   # one second of empty reads
        rgb = e.step(np.zeros(0, dtype=np.float32), "pulse", WHITE, PALETTE)
    assert max(rgb) == 0


def test_a_tick_between_audio_packets_is_harmless():
    e = engine.Engine(48000)
    out = []
    for i, c in enumerate(chunks(song(5))):
        out.append(e.step(c if i % 3 else np.zeros(0, dtype=np.float32), "spectrum", WHITE, PALETTE))
    assert bright(np.array(out[WARM:], dtype=float)).mean() > 0.3


# ---- Meter ----------------------------------------------------------------------------------------

def test_meter_runs_quiet_to_peak_in_its_colours():
    r = render(song(), "meter")                          # the defaults
    pos = r.pos[WARM:]
    red = np.mean(pos >= 2 / 3)
    assert 0.1 <= red <= 0.35, f"peak colour for the peaks only: {red:.0%}"
    assert np.mean(pos < 1 / 3) > 0.1, "and the quiet colour shows too"


def test_meter_uses_the_picked_colours():
    blue = [(0, 0, 255)] * 3
    rgb = render(song(5), "meter", colors=blue).rgb
    assert np.all(rgb[:, :2] == 0)


def test_gradient_stops_and_blend():
    g, y, r = (0, 255, 0), (255, 204, 0), (255, 0, 0)
    assert engine.gradient(0, (g, y, r)) == g
    assert engine.gradient(0.5, (g, y, r)) == y
    assert engine.gradient(1, (g, y, r)) == r
    assert engine.gradient(0.25, (g, y, r)) == (128, 230, 0)


# ---- Spectrum colour balance ----------------------------------------------------------------------

def test_sustained_sounds_stay_lit():
    """A held chord or a vocal is music, not hiss: its band lights from the start."""
    held = signals.kick(20) + 2 * signals.pad(20)
    green = render(held, "spectrum").rgb[:, 1] / 255
    assert green[15:90].mean() >= 0.3 and green.mean() >= 0.3, (green[15:90].mean(), green.mean())
    vocals = render(song(), "spectrum").rgb[WARM:]
    assert vocals[:, 1].mean() >= 40, "the mids (vocal, pad) show in Spectrum"


def test_music_right_after_noise_lights_at_once():
    x = np.concatenate((signals.pink(5, -50), song(5)))
    b = bright(render(x, "pulse").rgb)
    assert b[160:200].mean() > 0.3


def test_spectrum_channels_follow_their_bands():
    lows = render(signals.bassline(10) + signals.kick(10), "spectrum").rgb[WARM:]
    highs = render(signals.hats(10, amp=0.5), "spectrum").rgb[WARM:]
    assert lows[:, 0].mean() > lows[:, 2].mean()
    assert highs[:, 2].mean() > highs[:, 0].mean()


def test_dynamics_pulls_close_bands_apart():
    assert engine._separate([0.9, 0.8, 0.3], 0) == pytest.approx([0.9, 0.8, 0.3])
    pulled = engine._separate([0.9, 0.8, 0.3], 100)
    assert pulled[0] == pytest.approx(0.9) and pulled[1] < 0.5 and pulled[2] < 0.01
    assert engine._separate([0, 0, 0], 100) == [0, 0, 0]


# ---- Beat -----------------------------------------------------------------------------------------

def beat_recall(x, bpm, bands=(100, 100, 100)):
    r = render(x, "beat", bands=bands)
    t = (np.arange(len(r.beats)) + 1) * TICK / 48000
    hits = t[r.beats]
    kicks = np.arange(0, len(x) / 48000, 60 / bpm)
    kicks = kicks[(kicks > 2) & (kicks < t[-1] - 0.2)]
    found = sum(np.any((hits >= k) & (hits <= k + 0.12)) for k in kicks)
    false = sum(not np.any((h >= kicks) & (h <= kicks + 0.12)) for h in hits[hits > 2])
    return found / len(kicks), false / max(1, len(hits[hits > 2]))


def test_beat_follows_the_kick():
    found, false = beat_recall(song(20, 124), 124)
    assert found >= 0.85 and false <= 0.15, (found, false)


def test_beat_still_fires_with_low_turned_down():
    found, _ = beat_recall(song(20, 124), 124, bands=(40, 100, 100))
    assert found >= 0.5, found


def test_beat_steps_through_the_palette_and_flashes():
    r = render(song(10, 124), "beat", dynamics=0)
    beats = np.flatnonzero(r.beats)
    assert len(beats) > 5
    colours = {tuple(np.sign(r.rgb[i])) for i in beats}
    assert len(colours) > 1, "each beat moves to another preset"


# ---- the spectrum view ---------------------------------------------------------------------------

def test_bars_shape_and_low_tone():
    e = render(signals.tone(2, 100), "pulse").engine
    assert len(e.bars) == sum(engine.BAR_COUNTS)
    assert 0 <= e.bars.min() and e.bars.max() <= 1
    assert np.argmax(e.bars) < engine.BAR_COUNTS[0]


@pytest.mark.parametrize("rate", [96000, 192000])
def test_bars_resolve_low_tones_at_high_rates(rate):
    for freq, bar in ((40, 1), (180, 7)):
        e = render(signals.tone(1, freq, rate=rate), "pulse", rate=rate, tick=rate // 30).engine
        assert abs(int(np.argmax(e.bars[:8])) - bar) <= 1


# ---- Auto -------------------------------------------------------------------------------------------

def history(x, mode="pulse", ticks=engine.AUTO_TICKS):
    e = engine.Engine(48000)
    out = []
    for c in chunks(x)[:ticks]:
        e.step(c, mode, WHITE, PALETTE)
        out.append((e.band_db, e.colour_levels))
    return out


def test_auto_ignores_silence_and_hiss():
    assert engine.auto_settings(history(np.zeros(48000 * 9)), "pulse", 0, LIMITS) is None
    assert engine.auto_settings(history(signals.pink(9, -40)), "pulse", 0, LIMITS) is None


@pytest.mark.parametrize("mode", MODES)
def test_auto_settings_are_in_range(mode):
    sens, bands, dynamics = engine.auto_settings(history(song(9)), mode, 7, LIMITS)
    assert sens == 7 and 0 <= dynamics <= 100
    assert max(bands) == 100 and min(bands) >= 40
    assert all(isinstance(v, int) for v in (sens, dynamics, *bands))


def test_auto_leads_with_the_band_that_moves():
    dbs = [[-20.0, -25.0, -30.0 + (10 if i % 2 else -10)] for i in range(engine.AUTO_TICKS)]
    _, bands, _ = engine.auto_settings([(d, [0.5] * 3) for d in dbs], "pulse", 0, LIMITS)
    assert bands == [40, 40, 100]


def test_auto_makes_spectrum_colourful():
    sens, bands, dynamics = engine.auto_settings(history(song(9)), "spectrum", 0, LIMITS)
    sat = saturation(render(song(9), "spectrum", gain=sens, bands=bands, dynamics=dynamics).rgb[WARM:]).mean()
    assert sat >= 0.6, (sens, bands, dynamics, sat)


@pytest.mark.parametrize("mode", ["pulse", "meter"])
def test_auto_makes_the_light_lively(mode):
    sens, bands, dynamics = engine.auto_settings(history(song(9)), mode, 0, LIMITS)
    x = level_of(render(song(9), mode, gain=sens, bands=bands, dynamics=dynamics), mode)
    assert x.std() >= 0.2, (sens, bands, dynamics, x.std())


# ---- cost ----------------------------------------------------------------------------------------

def test_a_tick_is_cheap():
    e = engine.Engine(48000)
    cs = chunks(song(5))
    t0 = time.perf_counter()
    for c in cs:
        e.step(c, "spectrum", WHITE, PALETTE)
    assert (time.perf_counter() - t0) / len(cs) < 0.002   # runs on the UI thread, 30 times a second


# ---- what the light bar shows --------------------------------------------------------------------

@pytest.mark.parametrize("rank, gain, spread, shaped", [
    (0.5, 0, 0, 0.5), (0.5, 20, 0, 0.6), (0.6, -20, 0, 0.5), (0.7, 0, 50, 0.9), (0.3, 0, 50, 0.1)])
def test_shaped_is_the_rank_after_gain_and_spread(rank, gain, spread, shaped):
    assert engine._shaped(rank, gain, spread) == pytest.approx(shaped)


@pytest.mark.parametrize("mode", MODES)
def test_the_engine_reports_the_light_and_where_the_music_stands_against_the_limits(mode):
    """`shown` is the light; `shaped` the rank after Gain and Spread, 0..1: where the
    level bar marks the music against the limits."""
    e = render(song(), mode, gain=10, dynamics=40).engine
    assert 0 <= e.shown <= 1 and 0 <= e.light <= 1
    assert e.shown == pytest.approx(e.light ** 2 if mode == "meter" else e.light), \
        "the light between the limits; in Meter shown is its place on the curve"
    assert e.shaped == pytest.approx(min(1.0, max(0.0, engine._shaped(e.rank, 10, 40))))


def test_light_is_what_shaped_makes_of_the_limits():
    for rank in (0.2, 0.5, 0.8):
        r = engine._shaped(rank, 10, 30)
        assert engine._light(rank, [20, 80], 10, 30) == pytest.approx(min(1, max(0, (r - 0.2) / 0.6)))


def test_silence_reports_no_light():
    e = render(np.zeros(48000 * 2), "pulse").engine
    assert e.shown == 0



# ---- the limits: the part of the music the light responds to ----------------------------------------

def test_rank_of_a_steady_sound_is_the_middle():
    from collections import deque
    h = deque([-20.0] * 50, maxlen=150)
    assert engine._rank(-20.0, h) == 0.5
    h.append(-5.0)
    assert engine._rank(-5.0, h) == 1.0, "the loudest lately reaches the very top"
    h.append(-90.0)
    assert engine._rank(-90.0, h) == 0.0
    assert engine._rank(-20.0, deque([-20.0])) == 0.5


@pytest.mark.parametrize("rank, light", [(0.05, 0.0), (0.1, 0.0), (0.5, 0.5), (0.9, 1.0), (0.97, 1.0)])
def test_light_is_dark_below_the_low_limit_and_full_above_the_high(rank, light):
    assert engine._light(rank, [10, 90], 0, 0) == pytest.approx(light)


def test_gain_has_no_curve_between_the_limits():
    assert engine._light(0.25, [0, 100], 0, 0) == pytest.approx(0.25)
    assert engine._light(0.75, [0, 100], 0, 0) == pytest.approx(0.75)


@pytest.mark.parametrize("mode", ["pulse", "spectrum", "meter"])
def test_raising_the_low_limit_darkens(mode):
    means = [level_of(render(song(), mode, limits=(low, 95)), mode).mean() for low in (0, 30, 60)]
    assert means[0] - means[1] >= 0.05 and means[1] - means[2] >= 0.05, np.round(means, 2)


@pytest.mark.parametrize("mode", ["pulse", "spectrum", "meter"])
def test_lowering_the_high_limit_brightens(mode):
    means = [level_of(render(song(), mode, limits=(5, high)), mode).mean() for high in (100, 70, 40)]
    assert means[1] - means[0] >= 0.05 and means[2] - means[1] >= 0.05, np.round(means, 2)


def test_a_narrow_top_range_flashes_only_on_the_loudest():
    b = bright(render(song(20, 124), "pulse", limits=(85, 95)).rgb[WARM:])
    assert np.median(b) <= 0.08 and b.max() >= 0.9, (np.median(b), b.max())
