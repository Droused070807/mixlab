"""Measurements of rendered audio. Source grids and cue scores are never inputs.

Each result names its basis:
  rendered_audio_dsp           computed directly from rendered samples
  rendered_audio_beat_model    Beat This! run on the rendered decks
  rendered_audio_stem_model    Demucs run on the rendered decks (estimate)
A measurement that could not be made is reported as not_measured or
insufficient_evidence, never as zero.
"""
import math

import numpy as np
from scipy.signal import butter, lfilter, resample_poly, sosfiltfilt, stft

from audio_engine.v7_evidence import SR, frame_rms, reconstruction
from audio_engine.v7_render import FADE, layout, mix

TARGET_DB = -18.
DSP, BEAT, STEM = "rendered_audio_dsp", "rendered_audio_beat_model", "rendered_audio_stem_model"


def db(x):
    return 20*np.log10(np.maximum(x, 1e-9))


def k_weight(x):
    """ITU-R BS.1770 K-weighting, coefficients derived for this sample rate."""
    k, q = math.tan(math.pi*1681.974450955533/SR), .7071752369554196
    vh = 10**(3.999843853973347/20)
    vb = vh**.4996667741545416
    a0 = 1+k/q+k*k
    x = lfilter([(vh+vb*k/q+k*k)/a0, 2*(k*k-vh)/a0, (vh-vb*k/q+k*k)/a0],
                [1, 2*(k*k-1)/a0, (1-k/q+k*k)/a0], x, axis=0)
    k, q = math.tan(math.pi*38.13547087602444/SR), .5003270373238773
    a0 = 1+k/q+k*k
    return lfilter([1, -2, 1], [1, 2*(k*k-1)/a0, (1-k/q+k*k)/a0], x, axis=0)


def windowed_loudness(weighted, seconds, hop):
    """Ungated LUFS of sliding windows, with window start times."""
    size, step = round(seconds*SR), round(hop*SR)
    power = np.concatenate([[0.], np.cumsum(np.sum(np.square(weighted, dtype=np.float64), axis=1))])
    starts = np.arange(0, len(weighted)-size+1, step)
    return starts/SR, -.691+10*np.log10(np.maximum((power[starts+size]-power[starts])/size, 1e-12))


def onset_envelope(x, hop=220):
    """Summed positive log-spectral flux at about 5 ms resolution."""
    _, _, z = stft(x.mean(1), SR, nperseg=1024, noverlap=1024-hop, boundary=None, padded=False)
    flux = np.maximum(np.diff(np.log1p(100*np.abs(z)), axis=1), 0).sum(0)
    return flux, hop/SR


def alignment_dsp(deck_a, deck_b, pre, overlap, bars, limit=.1):
    """Windowed onset cross-correlation of the two rendered decks.

    Positive lag: B sounds late. Lags beyond 100 ms are outside the search and
    would alias onto neighbouring subdivisions, so edge peaks do not count.
    """
    span = slice(pre, pre+overlap)
    (ea, step), (eb, _) = onset_envelope(deck_a[span]), onset_envelope(deck_b[span])
    bar = overlap/SR/bars/step
    size, reach = round(2*bar), round(limit/step)
    lags, where = [], []
    count = 0
    for start in np.arange(0, min(len(ea), len(eb))-size+1, bar).astype(int):
        count += 1
        a, b = ea[start:start+size], eb[start:start+size]
        a, b = a-a.mean(), b-b.mean()
        scale = math.sqrt(float(a@a)*float(b@b))
        if scale <= 1e-9:
            continue
        shifts = range(-reach, reach+1)
        c = np.array([a[max(0, -s):size-max(0, s)]@b[max(0, s):size-max(0, -s)] for s in shifts])/scale
        i = int(np.argmax(c))
        if c[i] < .2 or i in (0, len(c)-1):
            continue
        curve = c[i-1]-2*c[i]+c[i+1]
        lags.append((i-reach+(.5*(c[i-1]-c[i+1])/curve if curve < 0 else 0))*step*1000)
        where.append((start+size/2)*step)
    result = dict(basis=DSP, windows=count, confidentWindows=len(lags), searchMs=limit*1000)
    if len(lags) < max(2, count/2):
        return dict(result, status="insufficient_evidence")
    slopes = [(lags[j]-lags[i])/(where[j]-where[i]) for i in range(len(lags)) for j in range(i+1, len(lags))]
    return dict(result, status="measured", medianLagMs=float(np.median(lags)),
                p95AbsLagMs=float(np.percentile(np.abs(lags), 95)),
                driftMsAcrossOverlap=float(np.median(slopes)*overlap/SR))


def alignment_model(deck_a, deck_b, pre, overlap, tracker):
    if tracker is None:
        return dict(basis=BEAT, status="not_measured")
    a = np.array(tracker(deck_a[:pre+overlap])[0])
    b = np.array(tracker(deck_b[pre:])[0])+pre/SR
    a = a[(a >= pre/SR) & (a <= (pre+overlap)/SR)]
    result = dict(basis=BEAT, model=tracker.name, revision=tracker.revision, beatsA=len(a))
    if len(a) < 8 or len(b) < 8:
        return dict(result, status="insufficient_evidence")
    offsets = b[np.argmin(np.abs(b[None]-a[:, None]), axis=1)]-a
    matched = np.abs(offsets) <= np.median(np.diff(a))/4
    result["matchedFraction"] = float(matched.mean())
    if matched.sum() < 8:
        return dict(result, status="insufficient_evidence")
    offsets, times = offsets[matched]*1000, a[matched]
    return dict(result, status="measured", medianOffsetMs=float(np.median(offsets)),
                p95AbsOffsetMs=float(np.percentile(np.abs(offsets), 95)),
                driftMsAcrossOverlap=float(np.polyfit(times, offsets, 1)[0]*overlap/SR))


def vocal_collision(deck_a, deck_b, left, right, pre, overlap, separator):
    """Fraction of overlap where both decks have audible estimated vocals.

    Decks are separated with their solo context and before the fader, then the
    fader is applied to the stems. The range across activity thresholds shows
    how far the answer depends on separation leakage.
    """
    if separator is None:
        return dict(basis=STEM, status="not_measured")
    size, levels, relative, checks = round(.1*SR), [], [], []
    for deck, audible, part in ((deck_a, left, slice(0, pre+overlap)), (deck_b, right, slice(pre, None))):
        source = deck[part]
        stems = separator(source)
        checks.append(reconstruction(source, stems))
        begin = pre-(part.start or 0)
        vocal = frame_rms(stems["vocals"][begin:begin+overlap], size)
        whole = np.maximum(frame_rms(source[begin:begin+overlap], size), 1e-9)
        fader = frame_rms(audible[pre:pre+overlap], size)/whole
        levels.append(db(vocal*fader))
        relative.append(vocal/whole)
    n = min(map(len, levels))
    active = lambda t: [(r[:n] >= t) & (v[:n] > -45) for r, v in zip(relative, levels)]
    fraction = lambda t: float(np.mean(np.logical_and(*active(t))))
    a, b = active(.1)
    ok = all(c["passed"] for c in checks)
    return dict(basis=STEM, status="measured" if ok else "insufficient_evidence",
                model=separator.name, revision=separator.revision,
                collisionFraction=fraction(.1), thresholdRange=[fraction(.2), fraction(.05)],
                vocalActiveA=float(a.mean()), vocalActiveB=float(b.mean()),
                reconstructionSnrDb=[round(c["snrDb"], 2) for c in checks],
                uncertainty="Stem estimate: leakage can create or hide vocals; reconstruction SNR does not measure separation quality.")


def bass_collision(left, right, pre, overlap):
    """Both decks strong below 150 Hz, and what summing them does to the level."""
    sos = butter(4, 150, fs=SR, btype="lowpass", output="sos")
    low = [sosfiltfilt(sos, x[pre:pre+overlap].astype(np.float64), axis=0) for x in (left, right)]
    size = round(.25*SR)
    a, b, total = (frame_rms(x, size) for x in (*low, low[0]+low[1]))
    both = (db(a) > -40) & (db(b) > -40) & (np.abs(db(a)-db(b)) < 10)
    summed = 10*np.log10(np.maximum(total[both]**2, 1e-18)/np.maximum(a[both]**2+b[both]**2, 1e-18))
    return dict(basis=DSP, status="measured", collisionFraction=float(both.mean()), cutoffHz=150,
                medianSummationDb=float(np.median(summed)) if len(summed) else None,
                worstCancellationDb=float(summed.min()) if len(summed) else None)


def loudness_and_energy(signal, pre, overlap, bars):
    weighted = k_weight(signal)
    regions = [weighted[:pre], weighted[pre:pre+overlap], weighted[pre+overlap:]]
    level = [float(windowed_loudness(r, len(r)/SR, 1)[1][0]) if len(r) >= SR else None for r in regions]
    times, momentary = windowed_loudness(weighted, .4, .1)
    jumps = np.abs(momentary[10:]-momentary[:-10])  # values one second apart
    loud = dict(basis=DSP, status="measured", weighting="BS.1770 K-weighting, ungated windows",
                beforeLufs=level[0], overlapLufs=level[1], afterLufs=level[2],
                maxOneSecondJumpLu=float(jumps.max()))
    if level[0] is not None and level[2] is not None:
        loud.update(beforeAfterDeltaLu=level[2]-level[0], overlapBumpLu=level[1]-max(level[0], level[2]))
    _, by_bar = windowed_loudness(weighted, overlap/SR/bars, overlap/SR/bars)
    steps = np.diff(by_bar)
    energy = dict(basis=DSP, status="measured", barLoudnessLufs=[round(float(v), 2) for v in by_bar],
                  maxBarStepLu=float(np.abs(steps).max()), barStepStdLu=float(np.std(steps)))
    return loud, energy


def discontinuity(signal, pre, overlap):
    """Spectral change and clicks at the three automation points.

    Each change is ranked against the clip's own changes away from those points:
    1.0 means nothing else in the excerpt changes as sharply.
    """
    _, times, z = stft(signal.mean(1), SR, nperseg=2048, noverlap=1024, boundary=None, padded=False)
    freqs = np.fft.rfftfreq(2048, 1/SR)
    edges = np.geomspace(40, 16000, 25)
    bands = np.stack([np.sum(np.abs(z[(freqs >= lo) & (freqs < hi)])**2, axis=0)
                      for lo, hi in zip(edges, edges[1:]) if ((freqs >= lo) & (freqs < hi)).any()])

    def change(t):
        a, b = (times >= t-.4) & (times < t), (times >= t) & (times < t+.4)
        spectra = [10*np.log10(bands[:, m].mean(1)+1e-9) for m in (a, b)]
        return float(np.sqrt(np.mean((spectra[1]-spectra[0])**2)))

    joins = dict(entry=pre, fadeStart=pre+round(overlap*(1-FADE)), exit=pre+overlap)
    if pre < .5*SR:  # the clip opens on the overlap, so there is no "before"
        del joins["entry"]
    elsewhere = np.array([change(t) for t in np.arange(.5, len(signal)/SR-.5, .1)
                          if all(abs(t-j/SR) > .5 for j in joins.values())])
    curvature = np.abs(np.diff(signal, n=2, axis=0)).max(1)
    near = np.zeros(len(curvature), bool)
    radius = round(.005*SR)
    for j in joins.values():
        near[max(0, j-radius):j+radius] = True
    background = max(float(curvature[~near].max()), 1e-9)
    result = {}
    for name, j in joins.items():
        d = change(j/SR)
        ratio = float(curvature[max(0, j-radius):j+radius].max())/background
        result[name] = dict(spectralChangeDb=d, percentileWithinClip=float(np.mean(elsewhere <= d)),
                            clickRatio=ratio, clickSuspected=bool(ratio > 1.5))
    return dict(basis=DSP, status="measured", joins=result,
                worstPercentile=max(r["percentileWithinClip"] for r in result.values()),
                clickSuspected=any(r["clickSuspected"] for r in result.values()))


def clipping(raw, gain):
    true_peak = float(np.abs(resample_poly(raw, 4, 1, axis=0)).max())
    peak = float(np.abs(raw).max())
    return dict(basis=DSP, status="measured", summedSamplePeakDbfs=float(db(peak)),
                summedTruePeakDbtp=float(db(true_peak)), overFullScaleSamples=int((np.abs(raw) >= 1).sum()),
                deliveredTruePeakDbtp=float(db(true_peak*gain)),
                note="Summed values describe the unlimited mix; previews are level-matched afterwards.")


def measure(deck_a, deck_b, cue, preroll, tracker=None, separator=None):
    pre, overlap, _ = layout(cue, preroll)
    raw, left, right = mix(deck_a, deck_b, cue, preroll)
    level = float(np.sqrt(np.mean(np.square(raw, dtype=np.float64))))
    if not math.isfinite(level) or level < 1e-6:
        raise ValueError("Silent or invalid render")
    gain = 10**(TARGET_DB/20)/level  # one fixed level for every arm
    signal, left, right = raw*gain, left*gain, right*gain
    loud, energy = loudness_and_energy(signal, pre, overlap, cue["bars"])
    return dict(beatAlignment=alignment_dsp(deck_a, deck_b, pre, overlap, cue["bars"]),
                beatAlignmentModel=alignment_model(deck_a, deck_b, pre, overlap, tracker),
                vocalCollision=vocal_collision(deck_a, deck_b, left, right, pre, overlap, separator),
                bassCollision=bass_collision(left, right, pre, overlap),
                loudnessContinuity=loud, energyContinuity=energy,
                clipping=clipping(raw, gain), discontinuity=discontinuity(signal, pre, overlap))


# Lower is better for all of these. (path, scale) - scales only set relative
# size in the experimental V7 cost; they are not learned or listener-validated.
SCALARS = dict(
    alignmentMs=(("beatAlignment", "p95AbsLagMs"), 35.),
    alignmentModelMs=(("beatAlignmentModel", "p95AbsOffsetMs"), 35.),
    vocalCollision=(("vocalCollision", "collisionFraction"), .5),
    bassCollision=(("bassCollision", "collisionFraction"), .5),
    loudnessJumpLu=(("loudnessContinuity", "maxOneSecondJumpLu"), 10.),
    barStepLu=(("energyContinuity", "maxBarStepLu"), 6.),
    joinChange=(("discontinuity", "worstPercentile"), 1.),
)


def scalars(metrics):
    """Flat comparable values; None whenever the measurement was not made."""
    return {name: metrics[group].get(key) if metrics[group]["status"] == "measured" else None
            for name, ((group, key), _) in SCALARS.items()}


def choose_v7(candidates):
    """Pick the best measured render. Experimental, hand-weighted, unvalidated.

    Compares only metrics available for every candidate, so a missing value can
    neither help nor hurt. Clicks and clearly misaligned decks are rejected.
    """
    usable = [(name, scalars(m)) for name, m in candidates
              if not m["discontinuity"]["clickSuspected"] and (scalars(m)["alignmentMs"] or 0) <= 50]
    if not usable:
        return None
    shared = [k for k in SCALARS if all(s[k] is not None for _, s in usable)]
    cost = lambda s: float(np.mean([min(s[k]/SCALARS[k][1], 1) for k in shared]))
    name, best = min(usable, key=lambda row: (cost(row[1]), row[0]))
    return dict(clip=name, cost=cost(best), metrics=shared, considered=len(candidates), usable=len(usable))
