import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "research/audio/input"
STEMS = ROOT / "research/audio/stems/v1"
BASE = ROOT / "research/audio/beat_research"

SR = 44100
NAMES = ["drums", "bass", "other", "vocals"]

def rms(x):
    return float(np.sqrt(np.mean(
        np.square(x, dtype=np.float64)
    )))

def db(x):
    return float(20 * np.log10(max(x, 1e-10)))

def decode(path):
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(path),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    return np.frombuffer(
        raw, dtype=np.float32
    ).reshape(-1, 2)

def sample(t):
    return int(round(t * SR))

library = {}
reconstruction = []

for path in sorted(INPUT.glob("*.mp3")):
    audio_id = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

    print("\n=====", path.name, "=====")

    original = decode(path)
    separated = {}

    for name in NAMES:
        stem, rate = sf.read(
            STEMS / path.stem / f"{name}.wav",
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert stem.shape[1] == 2
        assert np.isfinite(stem).all()

        separated[name] = stem

    lengths = [
        len(original),
        *[len(s) for s in separated.values()]
    ]

    difference = max(lengths) - min(lengths)

    assert difference <= sample(0.02), (
        "Original/stem length mismatch"
    )

    n = min(lengths)
    original = original[:n]

    separated = {
        k: v[:n]
        for k, v in separated.items()
    }

    combined = sum(separated.values())
    residual = original - combined

    original_rms = rms(original)
    combined_rms = rms(combined)
    residual_rms = rms(residual)

    snr = db(
        original_rms / max(residual_rms, 1e-10)
    )

    correlation = float(np.corrcoef(
        original.ravel(),
        combined.ravel()
    )[0, 1])

    record = {
        "audioId": audio_id,
        "filename": path.name,
        "duration": n / SR,
        "originalRms": original_rms,
        "reconstructedRms": combined_rms,
        "residualRms": residual_rms,
        "reconstructionSnrDb": snr,
        "correlation": correlation,
        "lengthDifferenceSamples": difference,
        "stemRms": {
            k: rms(v)
            for k, v in separated.items()
        }
    }

    reconstruction.append(record)

    print("Original RMS:", round(original_rms, 6))
    print("Combined RMS:", round(combined_rms, 6))
    print("Residual RMS:", round(residual_rms, 6))
    print("Reconstruction SNR:", round(snr, 3), "dB")
    print("Correlation:", round(correlation, 6))
    print("Length difference:", difference, "samples")

    library[audio_id] = {
        "original": original,
        "stems": separated
    }

candidates = json.loads(
    (BASE / "transition_candidates.json").read_text()
)

def analyze_section(audio_id, start, end):
    track = library[audio_id]

    i = sample(start)
    j = sample(end)

    assert 0 <= i < j <= len(track["original"])

    original = track["original"][i:j]
    reference = rms(original)

    features = {}

    for name, audio in track["stems"].items():
        section = audio[i:j]

        # Measure activity in 250 ms windows.
        frame = sample(0.25)

        levels = np.array([
            rms(section[k:k+frame])
            for k in range(0, len(section), frame)
        ])

        features[name] = {
            "rms": rms(section),
            "relativeDb": db(
                rms(section) / max(reference, 1e-10)
            ),
            "activityPct": float(
                np.mean(
                    levels > reference * 0.10
                ) * 100
            ),
            "frameRms": levels.tolist()
        }

    return {
        "originalRms": reference,
        "stems": features
    }

results = []

for rank, c in enumerate(candidates, 1):
    a = analyze_section(
        c["outgoingAudioId"],
        c["outgoingStart"],
        c["outgoingEnd"]
    )

    b = analyze_section(
        c["incomingAudioId"],
        c["incomingStart"],
        c["incomingEnd"]
    )

    av = a["stems"]["vocals"]["activityPct"]
    bv = b["stems"]["vocals"]["activityPct"]

    energy_difference = db(
        b["originalRms"] /
        max(a["originalRms"], 1e-10)
    )

    drum_difference = db(
        b["stems"]["drums"]["rms"] /
        max(a["stems"]["drums"]["rms"], 1e-10)
    )

    result = {
        "rank": rank,
        "candidate": c,
        "outgoingFeatures": a,
        "incomingFeatures": b,
        "energyDifferenceDb": energy_difference,
        "drumDifferenceDb": drum_difference,
        "vocalActivityProduct": av * bv / 100,
        "status": "EXPERIMENTAL"
    }

    results.append(result)

    if rank <= 10:
        print(f"\n===== CANDIDATE #{rank} =====")
        print("Original score:", c["score"])

        print(
            "Outgoing vocal activity:",
            round(av, 2), "%"
        )

        print(
            "Incoming vocal activity:",
            round(bv, 2), "%"
        )

        print(
            "Vocal activity product:",
            round(result["vocalActivityProduct"], 2)
        )

        print(
            "Energy difference:",
            round(energy_difference, 2), "dB"
        )

        print(
            "Drum difference:",
            round(drum_difference, 2), "dB"
        )

output = BASE / "stem_analysis.json"

output.write_text(json.dumps({
    "version": "9.3c.3",
    "model": "htdemucs",
    "reconstruction": reconstruction,
    "transitions": results
}, indent=2, allow_nan=False))

print("\n===== STEM ANALYSIS COMPLETE =====")
print("Tracks analyzed:", len(reconstruction))
print("Transitions analyzed:", len(results))
print("Saved:", output)
print("Production modified: NO")
