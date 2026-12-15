import json
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"

SR = 44100
FRAME = 4410
STEP = FRAME / SR

data = json.loads(
    (BASE / "harmonic_intelligence.json").read_text()
)

validation = json.loads(
    (BASE / "stem_library_validation.json").read_text()
)

fix = json.loads(
    (BASE / "stem_alignment_fix.json").read_text()
)

NAMES = ["drums", "bass", "other", "vocals"]

def rms_frames(audio):
    n = len(audio) // FRAME

    assert n > 0

    blocks = audio[:n*FRAME].reshape(
        n, FRAME, 2
    )

    return np.sqrt(
        np.mean(
            blocks**2,
            axis=(1, 2),
            dtype=np.float64
        )
    )

def rms(values):
    return float(np.sqrt(
        np.mean(values**2)
    ))

def db_ratio(a, b):
    return float(20*np.log10(
        max(a, 1e-9) /
        max(b, 1e-9)
    ))

library = {}

for row in validation["tracks"]:
    aid = row["audioId"]
    filename = row["filename"]

    source = ROOT / "input" / filename

    assert hashlib.sha256(
        source.read_bytes()
    ).hexdigest() == aid

    folder = (
        ROOT / "stems/v1"
        / source.stem
    )

    valid_start = 0.
    valid_end = row["duration"]

    if aid == fix["audioId"]:
        assert fix["status"] == "PASS"

        folder = (
            ROOT / "stems/aligned_v1"
            / source.stem
        )

        valid_start = fix["validStartSeconds"]
        valid_end = fix["validEndSeconds"]

    elif row["status"] != "PASS":
        continue

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(source),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    original = np.frombuffer(
        raw, dtype=np.float32
    ).reshape(-1, 2)

    assert np.isfinite(original).all()

    features = {
        "original": rms_frames(original)
    }

    del original, raw

    for name in NAMES:
        audio, rate = sf.read(
            folder / f"{name}.wav",
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert audio.shape[1] == 2
        assert np.isfinite(audio).all()

        features[name] = rms_frames(audio)

        del audio

    library[aid] = {
        "features": features,
        "validStart": valid_start,
        "validEnd": valid_end,
        "originalRms": row["originalRms"]
        if "originalRms" in row
        else rms(features["original"])
    }

    print(
        "FEATURES READY:",
        filename,
        "| Frames:",
        len(features["original"])
    )

def section(aid, start, end):
    if aid not in library:
        return None

    track = library[aid]

    if (
        start < track["validStart"]
        or end > track["validEnd"]
    ):
        return None

    # Only use complete 100ms frames
    # inside the requested section.
    lo = int(np.ceil(start / STEP))
    hi = int(np.floor(end / STEP))

    features = track["features"]

    hi = min(
        hi,
        min(len(v) for v in features.values())
    )

    if hi-lo < 10:
        return None

    return {
        name: values[lo:hi]
        for name, values in features.items()
    }

def interpolate(values, n):
    return np.interp(
        np.linspace(0, 1, n),
        np.linspace(0, 1, len(values)),
        values
    )

def collision(a, b, ga, gb, ta, tb):
    av = a * ga
    bv = b * gb

    active = (
        (av > ta) &
        (bv > tb)
    )

    return float(np.mean(active)*100)

results = []

for c in data["candidates"]:
    aid = c["outgoingAudioId"]
    bid = c["incomingAudioId"]

    a = section(
        aid,
        c["outgoingStart"],
        c["outgoingEnd"]
    )

    b = section(
        bid,
        c["incomingStart"],
        c["incomingEnd"]
    )

    if a is None or b is None:
        continue

    n = max(
        len(a["original"]),
        len(b["original"])
    )

    a = {
        k: interpolate(v, n)
        for k, v in a.items()
    }

    b = {
        k: interpolate(v, n)
        for k, v in b.items()
    }

    x = np.linspace(0, 1, n)

    ga = np.cos(x*np.pi/2)
    gb = np.sin(x*np.pi/2)

    # Provisional vocal activity thresholds:
    # 10% of local mix RMS, with a floor
    # relative to whole-track RMS.
    ta = max(
        .1*rms(a["original"]),
        .03*library[aid]["originalRms"],
        1e-6
    )

    tb = max(
        .1*rms(b["original"]),
        .03*library[bid]["originalRms"],
        1e-6
    )

    smooth_collision = collision(
        a["vocals"], b["vocals"],
        ga, gb, ta, tb
    )

    # Alternative vocal handoff
    # without changing other stems.
    va = np.clip(
        (x-.35)/.15, 0, 1
    )

    vb = np.clip(
        (x-.50)/.15, 0, 1
    )

    handoff_collision = collision(
        a["vocals"], b["vocals"],
        np.cos(va*np.pi/2),
        np.sin(vb*np.pi/2),
        ta, tb
    )

    differences = {
        name: db_ratio(
            rms(b[name]),
            rms(a[name])
        )
        for name in [
            "original", "drums",
            "bass", "other"
        ]
    }

    # Approximate uncorrelated energy sum.
    # This is not a rendered audio measurement.
    predicted = np.sqrt(
        (a["original"]*ga)**2 +
        (b["original"]*gb)**2
    )

    reference = np.sqrt(
        (rms(a["original"])*ga)**2 +
        (rms(b["original"])*gb)**2
    )

    relative = 20*np.log10(
        np.maximum(predicted, 1e-9) /
        np.maximum(reference, 1e-9)
    )

    energy_dip = float(
        np.percentile(relative, 10)
    )

    results.append({
        **c,
        "energyDifferenceDb":
            differences["original"],
        "drumDifferenceDb":
            differences["drums"],
        "bassDifferenceDb":
            differences["bass"],
        "instrumentDifferenceDb":
            differences["other"],
        "outgoingVocalActivityPct":
            float(np.mean(a["vocals"] > ta)*100),
        "incomingVocalActivityPct":
            float(np.mean(b["vocals"] > tb)*100),
        "smoothVocalCollisionPct":
            smooth_collision,
        "handoffVocalCollisionPct":
            handoff_collision,
        "predictedEnergyDipP10Db":
            energy_dip,
        "dynamicsStatus": "EXPERIMENTAL"
    })

results.sort(key=lambda r: (
    r["smoothVocalCollisionPct"],
    abs(r["energyDifferenceDb"]),
    r["beatDriftP95Ms"]
))

print("\n===== LOW COLLISION EXAMPLES =====")

for r in results[:10]:
    print(
        f"{r['outgoing']} -> {r['incoming']}"
        f" | Vocals "
        f"{r['smoothVocalCollisionPct']:.1f}%"
        f" | Energy "
        f"{r['energyDifferenceDb']:+.2f}dB"
    )

print("\n===== HIGH COLLISION EXAMPLES =====")

high = sorted(
    results,
    key=lambda r: -r["smoothVocalCollisionPct"]
)

for r in high[:10]:
    print(
        f"{r['outgoing']} -> {r['incoming']}"
        f" | Smooth "
        f"{r['smoothVocalCollisionPct']:.1f}%"
        f" | Handoff "
        f"{r['handoffVocalCollisionPct']:.1f}%"
    )

output = BASE / "transition_dynamics.json"

output.write_text(json.dumps({
    "version": "9.3e.4",
    "status": "RESEARCH_ONLY",
    "frameSeconds": STEP,
    "candidates": results
}, indent=2, allow_nan=False))

print("\n===== DYNAMICS ANALYSIS COMPLETE =====")
print("Tracks:", len(library))
print("Input candidates:", len(data["candidates"]))
print("Analyzed candidates:", len(results))

print("Zero estimated vocal collision:", sum(
    r["smoothVocalCollisionPct"] == 0
    for r in results
))

print("High vocal collision (>25%):", sum(
    r["smoothVocalCollisionPct"] > 25
    for r in results
))

print("Improved by vocal handoff:", sum(
    r["handoffVocalCollisionPct"] <
    r["smoothVocalCollisionPct"]
    for r in results
))

print("Energy difference within 3dB:", sum(
    abs(r["energyDifferenceDb"]) <= 3
    for r in results
))

print("Saved:", output)
print("Production modified: NO")
