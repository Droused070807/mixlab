import json
from pathlib import Path

import librosa
import numpy as np

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"

SR = 22050
HOP = 512

data = json.loads(
    (BASE / "local_tempo_candidates.json").read_text()
)

validation = json.loads(
    (BASE / "stem_library_validation.json").read_text()
)

fix = json.loads(
    (BASE / "stem_alignment_fix.json").read_text()
)

NOTES = [
    "C", "C#", "D", "D#", "E", "F",
    "F#", "G", "G#", "A", "A#", "B"
]

MAJOR = np.array([
    6.35, 2.23, 3.48, 2.33,
    4.38, 4.09, 2.52, 5.19,
    2.39, 3.66, 2.29, 2.88
])

MINOR = np.array([
    6.33, 2.68, 3.52, 5.38,
    2.60, 3.53, 2.54, 4.75,
    3.98, 2.69, 3.34, 3.17
])

MAJOR_CAMELOT = [
    8, 3, 10, 5, 12, 7,
    2, 9, 4, 11, 6, 1
]

MINOR_CAMELOT = [
    5, 12, 7, 2, 9, 4,
    11, 6, 1, 8, 3, 10
]

def key_estimate(profile):
    profile = np.asarray(profile)

    if np.std(profile) < 1e-8:
        return None

    scores = []

    for mode, template, wheel in [
        ("major", MAJOR, MAJOR_CAMELOT),
        ("minor", MINOR, MINOR_CAMELOT)
    ]:
        for pitch in range(12):
            shifted = np.roll(template, pitch)

            score = float(np.corrcoef(
                profile, shifted
            )[0, 1])

            scores.append({
                "key": NOTES[pitch],
                "mode": mode,
                "camelot": (
                    str(wheel[pitch])
                    + ("B" if mode == "major" else "A")
                ),
                "correlation": score
            })

    scores.sort(
        key=lambda x: x["correlation"],
        reverse=True
    )

    best = scores[0].copy()

    best["margin"] = (
        scores[0]["correlation"]
        - scores[1]["correlation"]
    )

    best["alternative"] = scores[1]["camelot"]

    best["status"] = (
        "SUPPORTED"
        if best["correlation"] >= .65
        and best["margin"] >= .05
        else "UNCERTAIN"
    )

    return best

def camelot_compatible(a, b):
    if a is None or b is None:
        return None

    if (
        a["status"] != "SUPPORTED"
        or b["status"] != "SUPPORTED"
    ):
        return None

    x, y = a["camelot"], b["camelot"]

    nx, ny = int(x[:-1]), int(y[:-1])

    if x == y:
        return "SAME_KEY"

    if nx == ny:
        return "RELATIVE_KEY"

    if x[-1] == y[-1]:
        distance = min(
            abs(nx-ny),
            12-abs(nx-ny)
        )

        if distance == 1:
            return "ADJACENT_KEY"

    return "OTHER"

def cosine(a, b):
    denom = np.linalg.norm(a)*np.linalg.norm(b)

    if denom < 1e-10:
        return None

    return float(np.clip(
        np.dot(a, b)/denom, 0, 1
    ))

library = {}
track_results = []

for row in validation["tracks"]:
    aid = row["audioId"]
    filename = row["filename"]

    folder = ROOT / "stems/v1" / Path(filename).stem

    valid_start = 0.
    valid_end = row["duration"]

    if aid == fix["audioId"]:
        assert fix["status"] == "PASS"

        folder = (
            ROOT / "stems/aligned_v1"
            / Path(filename).stem
        )

        valid_start = fix["validStartSeconds"]
        valid_end = fix["validEndSeconds"]

    elif row["status"] != "PASS":
        print("SKIPPING UNVALIDATED:", filename)
        continue

    bass, _ = librosa.load(
        folder / "bass.wav",
        sr=SR, mono=True
    )

    other, _ = librosa.load(
        folder / "other.wav",
        sr=SR, mono=True
    )

    n = min(len(bass), len(other))

    harmonic = bass[:n] + other[:n]

    chroma = librosa.feature.chroma_stft(
        y=harmonic,
        sr=SR,
        n_fft=4096,
        hop_length=HOP,
        norm=None
    )

    assert np.isfinite(chroma).all()

    times = librosa.frames_to_time(
        np.arange(chroma.shape[1]),
        sr=SR, hop_length=HOP
    )

    valid = (
        (times >= valid_start)
        & (times < valid_end)
    )

    profile = chroma[:, valid].mean(axis=1)

    key = key_estimate(profile)

    library[aid] = {
        "chroma": chroma,
        "times": times,
        "validStart": valid_start,
        "validEnd": valid_end
    }

    track_results.append({
        "audioId": aid,
        "filename": filename,
        "estimatedKey": key
    })

    print("\n=====", filename, "=====")
    print("Estimated key:", key)

section_cache = {}

def section(aid, start, end):
    cache_key = (aid, start, end)

    if cache_key in section_cache:
        return section_cache[cache_key]

    if aid not in library:
        return None

    track = library[aid]

    if (
        start < track["validStart"]
        or end > track["validEnd"]
    ):
        return None

    mask = (
        (track["times"] >= start)
        & (track["times"] < end)
    )

    frames = track["chroma"][:, mask]

    if frames.shape[1] < 8:
        return None

    profile = frames.mean(axis=1)

    result = {
        "profile": profile,
        "key": key_estimate(profile),
        "frames": frames
    }

    section_cache[cache_key] = result

    return result

results = []

for c in data["candidates"]:
    a = section(
        c["outgoingAudioId"],
        c["outgoingStart"],
        c["outgoingEnd"]
    )

    b = section(
        c["incomingAudioId"],
        c["incomingStart"],
        c["incomingEnd"]
    )

    if a is None or b is None:
        continue

    similarity = cosine(
        a["profile"], b["profile"]
    )

    # Compare corresponding portions of the overlap.
    similarities = []

    for af, bf in zip(
        np.array_split(a["frames"], 8, axis=1),
        np.array_split(b["frames"], 8, axis=1)
    ):
        value = cosine(
            af.mean(axis=1),
            bf.mean(axis=1)
        )

        if value is not None:
            similarities.append(value)

    results.append({
        **c,
        "outgoingKey": a["key"],
        "incomingKey": b["key"],
        "camelotCompatibility": camelot_compatible(
            a["key"], b["key"]
        ),
        "chromaSimilarity": similarity,
        "localChromaSimilarity": (
            float(np.mean(similarities))
            if similarities else None
        ),
        "harmonicStatus": "EXPERIMENTAL"
    })

results.sort(key=lambda r: (
    -(r["localChromaSimilarity"]
      if r["localChromaSimilarity"] is not None
      else -1),
    r["beatDriftP95Ms"]
))

print("\n===== HARMONIC CANDIDATES =====")

for r in results[:15]:
    a = r["outgoingKey"] or {}
    b = r["incomingKey"] or {}

    print(
        f"{r['outgoing']} -> {r['incoming']}"
        f" | {a.get('camelot', '?')}"
        f"/{b.get('camelot', '?')}"
        f" | {r['camelotCompatibility']}"
        f" | Chroma {r['localChromaSimilarity']}"
    )

output = BASE / "harmonic_intelligence.json"

output.write_text(json.dumps({
    "version": "9.3e.3",
    "status": "RESEARCH_ONLY",
    "tracks": track_results,
    "candidates": results
}, indent=2, allow_nan=False))

print("\n===== HARMONIC ANALYSIS COMPLETE =====")
print("Tracks:", len(track_results))
print("Candidates:", len(results))

for label in [
    "SAME_KEY",
    "RELATIVE_KEY",
    "ADJACENT_KEY",
    "OTHER",
    None
]:
    print(
        label,
        sum(
            r["camelotCompatibility"] == label
            for r in results
        )
    )

print("Saved:", output)
print("Production modified: NO")
