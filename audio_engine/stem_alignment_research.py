import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import correlate, correlation_lags

ROOT = Path("research/audio")
SR = 44100

path = ROOT / "input/KaizanBlu - Mirage.mp3"
folder = ROOT / "stems/v1" / path.stem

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

combined = None

for name in ["drums", "bass", "other", "vocals"]:
    audio, sr = sf.read(
        folder / f"{name}.wav",
        dtype="float32",
        always_2d=True
    )

    assert sr == SR
    assert np.isfinite(audio).all()

    if combined is None:
        combined = audio.copy()
    else:
        assert combined.shape == audio.shape
        combined += audio

def metrics(a, b):
    a = a.astype(np.float64)
    b = b.astype(np.float64)

    signal = np.mean(a ** 2)
    noise = np.mean((a - b) ** 2)

    return {
        "snrDb": float(
            10 * np.log10(
                max(signal, 1e-20) /
                max(noise, 1e-20)
            )
        ),
        "correlation": float(
            np.corrcoef(
                a[::10].ravel(),
                b[::10].ravel()
            )[0, 1]
        )
    }

n = min(len(original), len(combined))

print("===== ORIGINAL VALIDATION =====")
print(metrics(original[:n], combined[:n]))

print("\n===== LOCAL ALIGNMENT SEARCH =====")

window = 12 * SR
max_lag = int(.25 * SR)

positions = np.linspace(
    2 * SR,
    n - window - 2 * SR,
    5
).astype(int)

results = []

for start in positions:
    a = original[start:start+window].mean(axis=1)
    b = combined[start:start+window].mean(axis=1)

    a = a - a.mean()
    b = b - b.mean()

    corr = correlate(a, b, method="fft")

    lags = correlation_lags(len(a), len(b))

    mask = np.abs(lags) <= max_lag

    lag = int(
        lags[mask][np.argmax(corr[mask])]
    )

    results.append({
        "positionSeconds": start / SR,
        "lagSamples": lag,
        "lagMs": lag / SR * 1000
    })

    print(
        f"At {start/SR:.1f}s"
        f" | Offset {lag:+d} samples"
        f" | {lag/SR*1000:+.3f} ms"
    )

offsets = [r["lagSamples"] for r in results]

lag = int(round(np.median(offsets)))

a_start = max(lag, 0)
b_start = max(-lag, 0)

length = min(
    len(original) - a_start,
    len(combined) - b_start
)

aligned = metrics(
    original[a_start:a_start+length],
    combined[b_start:b_start+length]
)

spread = max(offsets) - min(offsets)

print("\n===== ALIGNMENT RESULT =====")
print("Median offset:", lag, "samples")
print("Offset spread:", spread, "samples")
print("Aligned SNR:", aligned["snrDb"])
print("Aligned correlation:", aligned["correlation"])

passed = (
    spread <= 5
    and aligned["snrDb"] >= 20
    and aligned["correlation"] >= .99
)

print(
    "Fixed-offset hypothesis:",
    "PASS" if passed else "REVIEW"
)

output = {
    "filename": path.name,
    "originalSamples": len(original),
    "stemSamples": len(combined),
    "windows": results,
    "medianOffsetSamples": lag,
    "offsetSpreadSamples": spread,
    "alignedMetrics": aligned,
    "fixedOffsetHypothesis": passed
}

dest = ROOT / "beat_research/stem_alignment_research.json"

dest.write_text(
    json.dumps(output, indent=2, allow_nan=False)
)

print("Saved:", dest)
print("Audio files modified: NO")
print("Production modified: NO")
