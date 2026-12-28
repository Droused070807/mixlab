"""Local shortlist. Similarity is a listening hypothesis, not a probability."""
import json
import math
from pathlib import Path
from functools import lru_cache
from statistics import fmean

from .preview import plan
from . import taste

BENCHMARK = Path(__file__).parent / "benchmarks/overlap_v1.json"
WEIGHTS = {"Rhythm": .30, "Tone": .25, "Texture": .20, "Level": .15, "Tempo": .10}


def pair_key(a, b):
    return ":".join(sorted((a, b)))


def preferences():
    votes = {}
    if BENCHMARK.is_file():
        for clip in json.loads(BENCHMARK.read_text())["clips"]:
            if clip.get("pairPreference") == "DISLIKED":
                votes[pair_key(clip["outgoingAudioId"], clip["incomingAudioId"])] = "avoid"
    for path in sorted(BENCHMARK.parent.glob("song_fit_*.json")):
        for clip in json.loads(path.read_text()):
            rating = clip.get("songFitRating")
            if clip.get("status") == "LISTENER_REVIEWED" and rating in range(1, 6):
                key = pair_key(clip["outgoingAudioId"], clip["incomingAudioId"])
                votes[key] = "avoid" if rating < 3 else "like" if rating > 3 else "neutral"
    return votes


def profile(track, start, duration):
    features = track["features"]
    step = features["frameStepSeconds"]
    lo, hi = round(start / step), round((start + duration) / step)
    rms = features["rms"][lo:hi]
    power = [v*v for v in rms]
    total = sum(power)
    if not rms or total / len(rms) < 1e-7:
        raise ValueError("Silent cue")
    bands = [sum(p*v for p, v in zip(power, features["frequencyBands"][band][lo:hi])) / total
             for band in ("bass", "lowMid", "mid", "highMid", "high")]
    # Fold attacks into a four-beat pattern, allowing adjacent subdivisions
    # to share weight when an onset falls between the analysis frames.
    bars = max(1, round(duration * track["tempo"]["spanBpm"] / 240))
    beat = duration / (4 * bars)
    groove = [0.] * 16
    for i, strength in enumerate(features["onsetStrength"][lo:hi], lo):
        phase = (i * step - start) * 4 / beat
        k = math.floor(phase)
        groove[k % 16] += strength * (1 - (phase-k))
        groove[(k+1) % 16] += strength * (phase-k)
    return groove, bands, 10*math.log10(total / len(rms)), track["pitch"]["chromaMean"]


def similarity(x, y):
    # Centering removes the common background in pitch and onset histograms.
    a, b = fmean(x), fmean(y)
    norm = math.sqrt(sum((v-a)**2 for v in x) * sum((v-b)**2 for v in y))
    if norm < 1e-9:
        return .5
    return min(1., max(0., .5 + .5 * sum((u-a)*(v-b) for u, v in zip(x, y))/norm))


def compare(a, b, cue):
    duration = cue["duration"]
    ratio = cue["ratio"]
    ga, ba, la, ca = profile(a, cue["startA"], duration)
    gb, bb, lb, cb = profile(b, cue["startB"], duration/ratio)
    return {"Rhythm": similarity(ga, gb), "Tone": similarity(ca, cb),
            "Texture": 1 - sum(abs(x-y) for x,y in zip(ba, bb))/2,
            "Level": max(0., 1 - abs(la-lb)/10),
            "Tempo": max(0., 1 - abs(1-ratio)/.08)}


INDEX = Path(__file__).resolve().parents[1] / "research/audio/embeddings_v1"
HYBRID = {"CLAP": .40, "EffNet": .25, "Rhythm": .15, "Tone": .10, "Level": .05, "Tempo": .05}
MODELS = {"CLAP": ("clap", 512), "EffNet": ("discogs-effnet-bs1-1", 1280)}


@lru_cache(maxsize=512)
def vector(path, modified, size):
    values = json.loads(path.read_text())
    if not isinstance(values, list) or len(values) != size or not math.isclose(
            math.fsum(v*v for v in values), 1, abs_tol=.001):
        raise ValueError("Invalid embedding")
    return values


def model_scores(a, b):
    scores = {}
    for label, (directory, size) in MODELS.items():
        paths = [INDEX / directory / (key + ".json") for key in (a, b)]
        try:
            x, y = [vector(p, p.stat().st_mtime_ns, size) for p in paths]
        except (ValueError, OSError, TypeError, OverflowError):
            return {}
        scores[label] = min(1., max(0., math.fsum(u*v for u,v in zip(x,y))))
    return scores


DJ_WEIGHTS = {"Rhythm": .45, "Tone": .25, "Texture": .15, "Level": .10, "Tempo": .05}


def shortlist(playable):
    """Keep the strongest semantic matches, with existing favorites protected."""
    indexed = [r for r in playable if r["vote"] != "avoid" and r.get("models")]
    indexed.sort(key=lambda r: (-r["discovery"], r["audioId"]))
    limit = min(16, max(6, math.ceil(len(indexed) / 2)))
    for position, row in enumerate(indexed, 1):
        row["discoveryRank"] = position
        row["shortlisted"] = position <= limit or row["vote"] == "like" or row["approved"]
    return bool(indexed)


def rank(seed, tracks, overrides, mode="classic", history=()):
    """History supplies taste examples without competing for a shortlist slot."""
    personal = taste.current() if mode == "personal" else None
    votes = preferences()
    votes.update(overrides)
    rows, playable, examples = [], [], []
    for candidates, reference in ((tracks, False), (history, True)):
        for other in candidates:
            if other["audioId"] == seed["audioId"]:
                continue
            key = pair_key(seed["audioId"], other["audioId"])
            vote = votes.get(key, "neutral")
            if reference and vote == "neutral":
                continue
            row = dict(audioId=other["audioId"], vote=vote, eligible=False,
                       planStatus="incompatible")
            if not reference:
                rows.append(row)
            try:
                cue = plan(seed, other)
            except ValueError:
                continue
            except (KeyError, TypeError, ZeroDivisionError):
                row["planStatus"] = "unavailable"
                continue
            row["approved"] = cue["approved"]
            row["planStatus"] = "plan_available"
            if mode != "classic":
                learned = model_scores(seed["audioId"], other["audioId"])
                if learned:
                    row["models"] = learned
                    row["discovery"] = .60*learned["CLAP"] + .40*learned["EffNet"]
            if not reference:
                playable.append(row)
            examples.append((row, other, cue, reference))

    use_index = mode == "two_stage" and shortlist(playable)
    for row, other, cue, reference in examples:
        if mode == "two_stage":
            if not use_index or not row.get("models"):
                row["shortlisted"] = not use_index or row["vote"] == "like" or row["approved"]
            if not row.get("shortlisted") and row["vote"] == "neutral":
                continue
        try:
            scores = compare(seed, other, cue)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        if mode == "hybrid" and row.get("models"):
            scores.update(row["models"])
            row["engine"] = "hybrid"
            weights = HYBRID
        elif use_index and row.get("models"):
            row["engine"] = "two_stage"
            weights = DJ_WEIGHTS
        else:
            row["engine"] = "classic"
            weights = WEIGHTS
        base = sum(scores[k]*w for k,w in weights.items())
        if personal and row.get("models"):
            blended = taste.predict(personal, {**scores, **row["models"]}, base)
            row.update(engine="personal", fitEstimate=round(5*(2*blended-base), 2),
                       trainingCount=personal["count"], classicScore=round(100*base))
            base = blended
        row.update(eligible=row["vote"] != "avoid", scores=scores, base=base)
    scored = [r for r, _, _, _ in examples if "scores" in r]
    # Only explicit song-pair votes inform taste. Transition ratings evaluate
    # a particular render and must never be treated as pair votes.
    examples = [r for r in scored if r["vote"] != "neutral"]
    for row in rows:
        if "scores" not in row:
            continue
        shift = 0.
        for ref in examples:
            if row is ref:
                continue
            weights = HYBRID if row["engine"] == ref["engine"] == "hybrid" else WEIGHTS
            if row["engine"] == ref["engine"] == "two_stage":
                weights = DJ_WEIGHTS
            distance = sum(w*(row["scores"][k]-ref["scores"][k])**2 for k,w in weights.items())
            shift += (1 if ref["vote"] == "like" else -1)*math.exp(-distance/.04)
        row["adjustment"] = round(6*math.tanh(shift), 1)
        row["compatibilityScore"] = min(100,max(0,row.get("classicScore", round(100*row["base"]))))
        row["score"] = min(100, max(0, round(100*row.pop("base") + row["adjustment"])))
        strong = row["score"] >= 60
        if row["engine"] == "personal":
            strong = strong and row["classicScore"] >= 60 and row["fitEstimate"] >= 3
        row["eligible"] = row["eligible"] and (strong or row["vote"] == "like" or row["approved"])
    for row in rows:
        if "models" in row:
            row["models"] = {k: round(100*v) for k,v in row["models"].items()}
            row["discovery"] = round(100*row["discovery"])
        if "scores" not in row:
            continue
        weights = {"two_stage": DJ_WEIGHTS, "hybrid": HYBRID, "classic": WEIGHTS, "personal": WEIGHTS}[row["engine"]]
        row["scores"] = {k: round(100*row["scores"][k]) for k in weights}
    return sorted(rows, key=lambda r: (r["eligible"], r["vote"] == "like",
                                       r.get("approved", False), r.get("score", -1)), reverse=True)
