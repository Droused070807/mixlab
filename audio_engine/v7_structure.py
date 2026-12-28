"""V7 structural predictions from bar features and stem envelopes.

Everything returned by analyze() is a heuristic or model prediction with an
uncalibrated score. Human annotations live in separate files, are never merged
into predictions, and are only used by evaluate().

python -m audio_engine.v7_structure AUDIO_ID [--annotations FILE]
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from audio_engine.cue_search_v6 import grid_indices, profiles
from audio_engine.v7_evidence import load_evidence

PHRASE = 8
EVENT_TYPES = ("boundary", "drop", "build", "breakdown", "vocal_entrance", "vocal_exit")
ACTIVE = .1  # vocal RMS relative to the recording, as in V3/V6


def per_bar(times, envelope, step, reduce=np.mean):
    out = np.full(len(times)-1, np.nan)
    for i, (start, end) in enumerate(zip(times, times[1:])):
        chunk = envelope[int(math.ceil(start/step)):int(math.ceil(end/step))]
        if len(chunk) >= 3:
            out[i] = reduce(chunk)
    return out


def novelty(features):
    """Mean of two-sided bar-block contrasts over 2, 4 and 8 bars. NaN = unknown.

    Left unclipped: saturated ties would shift peaks to an earlier bar.
    """
    n = len(features)
    curves = np.full((3, n+1), np.nan)
    for row, size in zip(curves, (2, 4, 8)):
        for i in range(size, n-size+1):
            left, right = features[i-size:i], features[i:i+size]
            if np.isfinite(left).all() and np.isfinite(right).all():
                row[i] = math.sqrt(np.mean((right.mean(0)-left.mean(0))**2))/2.5
    known = np.isfinite(curves)
    total = np.where(known, curves, 0).sum(0)
    # Require the four-bar scale, so edge values are not based on two bars alone.
    return np.where(known[1], total/np.maximum(known.sum(0), 1), np.nan)


def peaks(curve, threshold=.3, radius=2):
    out = []
    for i, value in enumerate(curve):
        if not np.isfinite(value) or value < threshold:
            continue
        window = curve[max(0, i-radius):i+radius+1]
        if value >= np.nanmax(window) and not (out and i-out[-1] <= radius):
            out.append(i)
    return out


def phrase_phase(curve):
    """Which bar number modulo eight carries the most change?"""
    scores = [float(np.nanmean(curve[p::PHRASE])) if np.isfinite(curve[p::PHRASE]).any() else 0.
              for p in range(PHRASE)]
    order = np.argsort(scores)[::-1]
    best, second = scores[order[0]], scores[order[1]]
    return dict(periodBars=PHRASE, phaseBar=int(order[0]), margin=float(best-second),
                ambiguous=bool(best-second < .05), provenance="prediction", verified=False,
                method="eight-bar novelty phase; the period itself is assumed, not detected")


def sections(features, boundaries, times):
    """Letter recurring textures. Letters are similarity groups, not verse/chorus."""
    edges = sorted({0, *boundaries, len(features)})
    groups, out = [], []
    for start, end in zip(edges, edges[1:]):
        block = features[start:end]
        block = block[np.isfinite(block).all(1)]
        if len(block) < 2:
            continue
        mean = block.mean(0)
        distances = [math.sqrt(np.mean((mean-g)**2)) for g in groups]
        if distances and min(distances) < .75:
            group = int(np.argmin(distances))
        else:
            group = len(groups)
            groups.append(mean)
        out.append(dict(startBar=start, endBar=end, start=float(times[start]), end=float(times[end]), group=group))
    counts = np.bincount([s["group"] for s in out]) if out else []
    for s in out:
        g = s["group"]
        s.update(group=chr(65+g) if g < 26 else f"G{g}", recurring=bool(counts[g] > 1),
                 provenance="prediction", verified=False)
    return out


def analyze(base, grid, stems):
    duration = float(base["duration"])
    beats, ids, bar_ok = grid_indices(grid, duration)
    times = beats[ids]
    x = profiles(base, times, bar_ok)  # rms dB, onset, bass, lowMid, mid, highMid, high (robust z)
    curve = novelty(x)
    boundaries = peaks(curve)
    reliable = stems.get("passed") is True
    step = float(stems["step"])
    level = {k: per_bar(times, np.asarray(stems[k+"Relative"], float), step)
             for k in ("bass", "drums")} if reliable else {}
    events = []

    def add(kind, bar, score, method, end=None):
        events.append(dict(type=kind, bar=int(bar), seconds=float(times[bar]),
                           endSeconds=None if end is None else float(times[end]),
                           score=round(float(np.clip(score, 0, 1)), 4), scoreCalibrated=False,
                           method=method, provenance="prediction", verified=False))

    for i in boundaries:
        add("boundary", i, curve[i], "multi-scale bar feature novelty")

    # Breakdown: at least four bars with both low end and drums well below the full arrangement.
    if level:
        low = np.ones(len(x), bool)
        for values in level.values():
            # Upper quartile, not median: mostly sparse songs still have breakdowns.
            low &= values < .5*np.nanpercentile(values, 75)
        method = "bass and drum stem envelopes"
    else:
        low = (x[:, 2] < -1) & (x[:, 1] < -.5)
        method = "bass-band and onset features; stems unavailable"
    quiet = []
    start = None
    for i, flag in enumerate([*low, False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if i-start >= 4:
                quiet.append((start, i))
                add("breakdown", start, min(1, (i-start)/16+.4), method, i)
            start = None

    # Drop: loudness and rhythmic/low-end activity rise together over four bars.
    for i in range(4, len(x)-3):
        before, after = x[i-4:i], x[i:i+4]
        if not (np.isfinite(before).all() and np.isfinite(after).all()):
            continue
        rise = after.mean(0)-before.mean(0)
        if rise[0] < 1 or max(rise[1], rise[2]) < .75 or i not in boundaries:
            continue
        ramp = 0.
        window = x[max(0, i-8):i]
        if len(window) >= 4 and np.isfinite(window).all():
            slope = np.polyfit(np.arange(len(window)), window[:, [1, 5, 6]].mean(1), 1)[0]
            if slope > .1:
                ramp = min(1., slope/.4)
                add("build", i-len(window), ramp, "rising onset/high-band slope into a rise", i)
        after_quiet = any(end in (i-1, i, i+1) for _, end in quiet)
        add("drop", i, .25*min(rise[0], 3)/1.5+.25*ramp+.25*after_quiet,
            "loudness and onset/bass rise"+(" after breakdown" if after_quiet else ""))

    # Vocal activity is a stem-model estimate, so nothing is claimed without the gate.
    if reliable:
        vocal = np.asarray(stems["vocalRelative"], float)
        active = per_bar(times, vocal, step, lambda c: np.mean(c >= ACTIVE))
        for i in range(2, len(active)-1):
            left, right = active[i-2:i], active[i:i+2]
            if (left < .15).all() and (right >= .5).all():
                add("vocal_entrance", i, right.mean()-left.mean(), "Demucs vocal envelope")
            elif (left >= .5).all() and (right < .15).all():
                add("vocal_exit", i, left.mean()-right.mean(), "Demucs vocal envelope")

    return dict(audioId=base["audioId"], bars=len(x), usableBars=int(np.isfinite(x).all(1).sum()),
                barTimes=[float(t) for t in times], phraseGrid=phrase_phase(curve),
                sections=sections(x, boundaries, times),
                events=sorted(events, key=lambda e: (e["seconds"], e["type"])),
                stemsUsed=reliable, gridModel=grid.get("model"), stemModel=stems.get("model") if reliable else None,
                status="unverified_predictions")


def load_annotations(path, audio_id):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data["audioId"] != audio_id or not str(data.get("annotator", "")).strip():
        raise ValueError("Annotation needs a matching audioId and a named annotator")
    for event in data["events"]:
        if event["type"] not in EVENT_TYPES or not math.isfinite(event["seconds"]) or event["seconds"] < 0:
            raise ValueError("Invalid annotation event")
    return data


def evaluate(result, annotations, tolerance=.5):
    """One-to-one event matching against a human annotation file."""
    report = {}
    for kind in sorted({e["type"] for e in annotations["events"]}):
        truth = sorted(e["seconds"] for e in annotations["events"] if e["type"] == kind)
        predicted = sorted(e["seconds"] for e in result["events"] if e["type"] == kind)
        i = j = hits = 0
        while i < len(truth) and j < len(predicted):
            if abs(truth[i]-predicted[j]) <= tolerance:
                hits, i, j = hits+1, i+1, j+1
            elif truth[i] < predicted[j]:
                i += 1
            else:
                j += 1
        report[kind] = dict(annotated=len(truth), predicted=len(predicted), matched=hits,
                            precision=hits/len(predicted) if predicted else None, recall=hits/len(truth))
    return dict(audioId=result["audioId"], annotator=annotations["annotator"], toleranceSeconds=tolerance, events=report)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("audio_id")
    p.add_argument("--annotations", type=Path)
    p.add_argument("--tolerance", type=float, default=.5)
    args = p.parse_args()
    result = analyze(*load_evidence(args.audio_id))
    if args.annotations:
        result = evaluate(result, load_annotations(args.annotations, args.audio_id), args.tolerance)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
