"""Offline V6 structural cue challenger.

Uses only existing local analysis, estimated beat/downbeat grids and gated
relative vocal envelopes. Scores structural-change and recurrence proxies,
not verified verse/chorus/drop annotations or rendered-audio measurements.
No production defaults, network access or hard-coded track pairs.
"""
import argparse
import json
import re
from pathlib import Path

import numpy as np

BARS = (4, 8, 16, 32)
BANDS = ("bass", "lowMid", "mid", "highMid", "high")
TAIL = 5.0  # same post-transition context used in preceding experiments


def vector(values, name, minimum=1):
    x = np.asarray(values, dtype=float)
    if x.ndim != 1 or len(x) < minimum or not np.isfinite(x).all() or (x < 0).any():
        raise ValueError("Invalid " + name)
    return x


def grid_indices(grid, duration):
    beats = vector(grid["beats"], "beats", 2)
    downs = vector(grid["downbeats"], "downbeats", 2)
    if any((np.diff(x) <= 0).any() or x[-1] > duration + .07 for x in (beats, downs)):
        raise ValueError("Invalid grid ordering or duration")
    ids = np.array([np.argmin(abs(beats - d)) for d in downs])
    valid = abs(beats[ids] - downs) <= .07
    bar_ok = valid[:-1] & valid[1:] & (np.diff(ids) == 4)
    return beats, ids, bar_ok


def profiles(analysis, times, bar_ok):
    """Aggregate local spectral/energy features into normalized bar profiles."""
    f = analysis["features"]
    step = float(f["frameStepSeconds"])
    if not np.isfinite(step) or step <= 0:
        raise ValueError("Invalid feature frame step")
    raw = [f["rms"], f["onsetStrength"], *(f["frequencyBands"][k] for k in BANDS)]
    columns = [vector(c, "feature", 3) for c in raw]
    if any(abs(len(c) * step - analysis["duration"]) > max(.15, 3 * step) for c in columns):
        raise ValueError("Feature duration mismatch")
    out = np.full((len(times) - 1, len(columns)), np.nan)
    for i, (start, end) in enumerate(zip(times, times[1:])):
        lo, hi = int(np.ceil(start / step)), int(np.ceil(end / step))
        if not bar_ok[i] or hi - lo < 3 or any(hi > len(c) for c in columns):
            continue
        vals = [float(np.mean(c[lo:hi])) for c in columns]
        vals[0] = 20 * np.log10(max(vals[0], 1e-8))
        vals[1] = np.log1p(vals[1])
        out[i] = vals
    good = np.isfinite(out).all(axis=1)
    if np.count_nonzero(good) < 8:
        raise ValueError("Insufficient valid structure features")
    center = np.median(out[good], axis=0)
    scale = np.maximum(np.median(abs(out[good] - center), axis=0),
                       [3., .10, .03, .03, .03, .03, .03])
    return np.clip((out - center) / scale, -6., 6.)


def structural_evidence(features):
    """Two-sided four-bar novelty and recurrence of the four following bars.

    Recurrence compares ordered bar profiles to non-overlapping, separated
    four-bar blocks. It is only a texture-repetition proxy, not melodic ID.
    Unknown edge/gap evidence stays None, rather than claiming a boundary.
    """
    n = len(features)
    blocks = {i: features[i:i+4] for i in range(n-3)
              if np.isfinite(features[i:i+4]).all()}
    result = []
    for i in range(n+1):
        row = dict(novelty=None, recurrence=None, energyChange=None)
        if i in blocks and i-4 in blocks:
            delta = blocks[i].mean(axis=0) - blocks[i-4].mean(axis=0)
            novelty = float(np.sqrt(np.mean(delta**2)))
            row["novelty"] = float(np.clip(novelty / 2.5, 0, 1))
            row["energyChange"] = ("rise" if delta[0] > 1 else
                                   "fall" if delta[0] < -1 else "other")
        if i in blocks:
            distances = [np.sqrt(np.mean((blocks[i] - block)**2))
                         for j, block in blocks.items() if abs(i-j) >= 8]
            if distances:
                row["recurrence"] = float(np.exp(-min(distances)))
        result.append(row)
    return result


def vocal_evidence(row, duration):
    snr, corr, delta, step = (float(row[k]) for k in
                             ("snrDb", "correlation", "lengthDifferenceMs", "step"))
    if (row["passed"] is not True or not np.isfinite([snr, corr, delta, step]).all()
            or snr < 20 or not .99 <= corr <= 1 or not 0 <= delta <= 10
            or not .01 <= step <= .5):
        raise ValueError("Vocal evidence failed reconstruction gate")
    envelope = vector(row["vocalRelative"], "vocal envelope")
    if abs(len(envelope) * step - duration) > max(.25, 2 * step):
        raise ValueError("Vocal envelope duration mismatch")
    return envelope, step


def prepare(analysis, grid, vocals):
    duration = float(analysis["duration"])
    if not np.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid duration")
    if not analysis["audioId"] == grid["audioId"] == vocals["audioId"]:
        raise ValueError("Recording ID mismatch")
    beats, ids, bar_ok = grid_indices(grid, duration)
    times = beats[ids]
    env, step = vocal_evidence(vocals, duration)
    structure = structural_evidence(profiles(analysis, times, bar_ok))
    return dict(duration=duration, beats=beats, ids=ids, bar_ok=bar_ok,
                times=times, structure=structure, env=env, step=step)


def windows(track, bars, incoming=False):
    times, ids = track["times"], track["ids"]
    for i in range(len(times) - bars):
        end = i + bars
        if not track["bar_ok"][i:end].all():
            continue
        start, finish = times[i], times[end]
        if finish > track["duration"] or (incoming and finish + TAIL / .92 > track["duration"]):
            continue
        if finish > len(track["env"]) * track["step"]:
            continue
        beat_offsets = track["beats"][ids[i]:ids[end]+1] - start
        yield i, float(start), float(finish-start), beat_offsets


def neutral(value):
    # Do not treat lack of context at track edges as a detected phrase.
    return .5 if value is None else value


def select(rows, key, count=3):
    selected = []
    for row in sorted(rows, key=lambda r: (r[key], r["startA"], r["startB"])):
        if any(abs(row["startA"]-r["startA"]) < 4 and
               abs(row["startB"]-r["startB"]) < 4 for r in selected):
            continue
        selected.append(row)
        if len(selected) == count:
            break
    return selected


def rank(a, b):
    result = {}
    for bars in BARS:
        rows = []
        wb = list(windows(b, bars, incoming=True))
        for ia, sa, da, ta in windows(a, bars):
            t = np.arange(.05, da, .1)
            if not len(t):
                continue
            ea = a["env"][np.floor((sa+t)/a["step"]).astype(int)] >= .1
            for ib, sb, db, tb in wb:
                ratio = da/db  # rendered duration/source duration
                if not .92 <= ratio <= 1.08:
                    continue
                drift = abs(ta-tb*ratio)
                peak = float(np.max(drift))
                if peak > .07:
                    continue
                p95 = float(np.percentile(drift, 95))
                if p95 > .035:
                    continue
                eb = b["env"][np.floor((sb+t/ratio)/b["step"]).astype(int)] >= .1
                simultaneous = ea & eb
                overlap = float(np.mean(simultaneous))
                # Activity at the actual entry and departure is a separate
                # feature, since overlap alone did not explain listening scores.
                edge = max(1, int(np.ceil(len(t)/bars)))
                entry = float(np.mean(simultaneous[:edge]))
                exit_ = float(np.mean(simultaneous[-edge:]))
                entry_b = b["structure"][ib]
                exit_a = a["structure"][ia+bars]
                exit_b = b["structure"][ib+bars]
                structure_gain = (.45*neutral(entry_b["novelty"])
                                  + .45*neutral(exit_a["novelty"])
                                  + .10*neutral(exit_b["novelty"]))
                recurrence = .5*(neutral(entry_b["recurrence"])
                                 + neutral(exit_b["recurrence"]))
                grid_cost = p95/.035
                rate_cost = abs(np.log(ratio))/.084
                baseline = .5*grid_cost + .2*rate_cost + .3*overlap
                cost = (.30*grid_cost + .10*rate_cost + .10*overlap
                        + .10*entry + .10*exit_ + .25*(1-structure_gain)
                        + .05*(1-recurrence))
                rows.append(dict(startA=sa, startB=sb, duration=da, ratio=ratio, bars=bars,
                                 beatDriftP95Ms=p95*1000, beatDriftMaxMs=peak*1000,
                                 vocalActivityOverlap=overlap, entryOverlap=entry,
                                 exitOverlap=exit_, incomingBoundary=entry_b,
                                 outgoingBoundary=exit_a, incomingEndBoundary=exit_b,
                                 structureScore=structure_gain, recurrenceScore=recurrence,
                                 v3CostOnEligibleSet=float(baseline), cost=float(cost)))
        result[str(bars)] = dict(eligible=len(rows), top=select(rows, "cost"),
                                 baselineTop=select(rows, "v3CostOnEligibleSet", 1))
    return result


def index(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Expected a list of research rows")
    out = {}
    for row in rows:
        aid = row["audioId"]
        if aid in out:
            raise ValueError("Duplicate recording in evidence export")
        out[aid] = row
    return out


def search(grids, vocals, analysis_dir, a_id, b_id):
    if a_id == b_id or not all(re.fullmatch(r"[0-9a-f]{64}", i) for i in (a_id, b_id)):
        raise ValueError("Distinct SHA-256 recording IDs required")
    g, v = index(grids), index(vocals)
    prepared = []
    for aid in (a_id, b_id):
        base = json.loads((Path(analysis_dir)/(aid+".json")).read_text(encoding="utf-8"))
        if base["audioId"] != aid:
            raise ValueError("Analysis ID mismatch")
        prepared.append(prepare(base, g[aid], v[aid]))
    return dict(status="experimental", candidatesByBars=rank(*prepared),
                recordingIds=[a_id,b_id], phraseVerified=False, listenerValidated=False,
                productionPromotion=False, renderedMetrics=False,
                evidence="estimated downbeats, bar texture change/repetition, relative vocal activity",
                baseline="V3 cost on V6 eligible set, not historical V3 replay")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("grids", "vocals", "analysis_dir", "a", "b"):
        p.add_argument(name)
    args = p.parse_args()
    try:
        result = search(args.grids, args.vocals, args.analysis_dir, args.a, args.b)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        p.exit(2, "V6 unavailable: "+str(exc)+"\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
