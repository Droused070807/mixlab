import json
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("research/audio")
INPUT = ROOT / "input"
STEMS = ROOT / "stems/v1"
OUTPUT = ROOT / "beat_research/stem_library_validation.json"

SR = 44100
NAMES = ["drums", "bass", "other", "vocals"]

def rms(x):
    return float(np.sqrt(np.mean(x**2, dtype=np.float64)))

def db(x):
    return float(20 * np.log10(max(x, 1e-12)))

results = []

for p in sorted(INPUT.glob("*.mp3")):
    print(f"\n===== {p.name} =====")

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(p),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    original = np.frombuffer(
        raw, dtype=np.float32
    ).reshape(-1, 2)

    assert len(original) > 0
    assert np.isfinite(original).all()

    combined = None
    stem_stats = {}
    expected_shape = None

    for name in NAMES:
        path = STEMS / p.stem / f"{name}.wav"

        audio, sr = sf.read(
            path,
            dtype="float32",
            always_2d=True
        )

        assert sr == SR
        assert audio.shape[1] == 2
        assert np.isfinite(audio).all()

        if expected_shape is None:
            expected_shape = audio.shape
        assert audio.shape == expected_shape

        if combined is None:
            combined = audio.copy()
        else:
            combined += audio

        level = rms(audio)

        stem_stats[name] = {
            "rms": level,
            "peak": float(np.max(np.abs(audio))),
            "relativeDb": db(
                level / max(rms(original), 1e-12)
            )
        }

        print(
            f"{name:8s} | "
            f"RMS {level:.6f} | "
            f"Relative {stem_stats[name]['relativeDb']:.2f} dB"
        )

    length_difference = len(combined) - len(original)

    n = min(len(combined), len(original))
    a = original[:n]
    b = combined[:n]

    residual = rms(a - b)
    snr = db(rms(a) / max(residual, 1e-12))

    correlation = float(
        np.corrcoef(
            a[::10].ravel(),
            b[::10].ravel()
        )[0, 1]
    )

    assert np.isfinite(correlation)

    passed = (
        abs(length_difference) <= 441
        and snr >= 20
        and correlation >= 0.99
    )

    vocal_db = stem_stats["vocals"]["relativeDb"]

    if vocal_db < -40:
        vocal_status = "NEGLIGIBLE"
    elif vocal_db < -20:
        vocal_status = "LOW"
    else:
        vocal_status = "SUBSTANTIAL"

    result = {
        "filename": p.name,
        "audioId": hashlib.sha256(
            p.read_bytes()
        ).hexdigest(),
        "duration": len(original) / SR,
        "reconstructionSnrDb": snr,
        "correlation": correlation,
        "lengthDifferenceSamples": length_difference,
        "vocalStatus": vocal_status,
        "stems": stem_stats,
        "status": "PASS" if passed else "REVIEW"
    }

    results.append(result)

    print("Reconstruction SNR:", round(snr, 3))
    print("Correlation:", round(correlation, 6))
    print("Length difference:", length_difference)
    print("Vocal signal:", vocal_status)
    print("Validation:", result["status"])

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

OUTPUT.write_text(json.dumps({
    "version": "9.3d.4",
    "model": "htdemucs",
    "tracks": results
}, indent=2, allow_nan=False))

print("\n===== LIBRARY VALIDATION COMPLETE =====")
print("Tracks:", len(results))
print("Passed:", sum(
    r["status"] == "PASS" for r in results
))
print("Needs review:", sum(
    r["status"] == "REVIEW" for r in results
))
print("Saved:", OUTPUT)
print("Production modified: NO")
