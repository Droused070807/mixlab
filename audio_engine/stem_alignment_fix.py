import json
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
SR = 44100

report = json.loads(
    (BASE / "stem_alignment_research.json").read_text()
)

assert report["fixedOffsetHypothesis"]
assert report["offsetSpreadSamples"] <= 5

path = ROOT / "input" / report["filename"]
source = ROOT / "stems/v1" / path.stem
target = ROOT / "stems/aligned_v1" / path.stem

target.mkdir(parents=True, exist_ok=True)

lag = report["medianOffsetSamples"]

raw = subprocess.check_output([
    "ffmpeg", "-v", "error",
    "-i", str(path),
    "-f", "f32le",
    "-ac", "2",
    "-ar", str(SR),
    "-"
])

original = np.frombuffer(
    raw, dtype=np.float32
).reshape(-1, 2)

n = len(original)

assert n == report["originalSamples"]

combined = np.zeros_like(original)
files = {}

a_start = max(lag, 0)
b_start = max(-lag, 0)

for name in ["drums", "bass", "other", "vocals"]:
    audio, rate = sf.read(
        source / f"{name}.wav",
        dtype="float32",
        always_2d=True
    )

    assert rate == SR
    assert audio.shape[1] == 2
    assert len(audio) == report["stemSamples"]
    assert np.isfinite(audio).all()

    length = min(
        n - a_start,
        len(audio) - b_start
    )

    assert length > 0

    corrected = np.zeros_like(original)

    corrected[a_start:a_start+length] = (
        audio[b_start:b_start+length]
    )

    dest = target / f"{name}.wav"

    sf.write(
        dest, corrected, SR,
        subtype="FLOAT"
    )

    saved, saved_rate = sf.read(
        dest,
        dtype="float32",
        always_2d=True
    )

    assert saved_rate == SR
    assert saved.shape == original.shape
    assert np.array_equal(saved, corrected)

    combined += saved
    files[name] = str(dest)

    print("ALIGNED:", name)

def metrics(a, b):
    a = a.astype(np.float64)
    b = b.astype(np.float64)

    signal = np.mean(a ** 2)
    noise = np.mean((a - b) ** 2)

    return {
        "snrDb": float(10 * np.log10(
            max(signal, 1e-20) /
            max(noise, 1e-20)
        )),
        "correlation": float(np.corrcoef(
            a[::10].ravel(),
            b[::10].ravel()
        )[0, 1])
    }

full = metrics(original, combined)

valid = metrics(
    original[a_start:a_start+length],
    combined[a_start:a_start+length]
)

passed = (
    full["snrDb"] >= 20
    and full["correlation"] >= .99
    and valid["snrDb"] >= 20
    and valid["correlation"] >= .99
)

result = {
    "version": "9.3d.6",
    "audioId": hashlib.sha256(
        path.read_bytes()
    ).hexdigest(),
    "filename": path.name,
    "offsetSamples": lag,
    "leadingPaddingSamples": a_start,
    "trailingPaddingSamples": (
        n - a_start - length
    ),
    "validStartSeconds": a_start / SR,
    "validEndSeconds": (
        a_start + length
    ) / SR,
    "fullTrackMetrics": full,
    "validRegionMetrics": valid,
    "files": files,
    "status": "PASS" if passed else "REVIEW"
}

output = BASE / "stem_alignment_fix.json"

output.write_text(json.dumps(
    result, indent=2, allow_nan=False
))

print("\n===== ALIGNMENT VALIDATION =====")
print("Offset:", lag, "samples")
print("Leading padding:", a_start)
print("Trailing padding:", n-a_start-length)
print("Full-track metrics:", full)
print("Valid-region metrics:", valid)
print("Status:", result["status"])
print("Saved:", output)
print("Original stems modified: NO")
print("Production modified: NO")

assert passed, "Corrected stems require review"
