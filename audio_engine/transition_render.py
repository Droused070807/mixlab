import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/audio/beat_research"
INPUT = ROOT / "research/audio/input"
OUTPUT = ROOT / "research/audio/previews/automix_v1"

OUTPUT.mkdir(parents=True, exist_ok=True)

SR = 44100
CONTEXT = 10
TOP_N = 5

candidates = json.loads(
    (BASE / "transition_candidates.json").read_text()
)

grids = {
    g["audioId"]: g
    for g in json.loads(
        (BASE / "pretrained_beat_benchmark.json").read_text()
    )
}

library = {}

for path in INPUT.glob("*.mp3"):
    audio_id = hashlib.sha256(path.read_bytes()).hexdigest()
    library[audio_id] = path

def decode(path):
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(path),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    audio = np.frombuffer(
        raw, dtype=np.float32
    ).reshape(-1, 2).copy()

    assert np.isfinite(audio).all()
    return audio

cache = {}

def load(audio_id):
    if audio_id not in cache:
        cache[audio_id] = decode(library[audio_id])
    return cache[audio_id]

def sample(t):
    return int(round(t * SR))

def stretch(audio, ratio):
    if abs(ratio - 1) < 0.00001:
        return audio.copy()

    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / "source.wav"
        target = Path(temp) / "target.wav"

        sf.write(source, audio, SR, subtype="FLOAT")

        subprocess.run([
            "rubberband",
            "--fine",
            "--time", str(ratio),
            str(source),
            str(target)
        ], check=True, capture_output=True)

        result, rate = sf.read(
            target, dtype="float32", always_2d=True
        )

        assert rate == SR
        assert np.isfinite(result).all()

        return result

def fit_length(audio, length):
    error = len(audio) - length

    if abs(error) > sample(0.05):
        raise ValueError(
            f"Stretch duration error: {error / SR:.4f}s"
        )

    if error >= 0:
        return audio[:length]

    return np.pad(
        audio,
        ((0, -error), (0, 0))
    )

def split_bass(audio):
    sos = butter(
        4, 180,
        fs=SR,
        btype="lowpass",
        output="sos"
    )

    bass = sosfiltfilt(sos, audio, axis=0)
    rest = audio - bass

    return bass, rest

def crossfade(a, b, mode):
    assert len(a) == len(b)

    x = np.linspace(0, 1, len(a))[:, None]

    ga = np.cos(x * np.pi / 2)
    gb = np.sin(x * np.pi / 2)

    if mode == "smooth":
        return a * ga + b * gb

    a_low, a_rest = split_bass(a)
    b_low, b_rest = split_bass(b)

    bass_x = np.clip(
        (x - 0.375) / 0.25, 0, 1
    )

    bass_a = np.cos(bass_x * np.pi / 2)
    bass_b = np.sin(bass_x * np.pi / 2)

    return (
        a_rest * ga
        + b_rest * gb
        + a_low * bass_a
        + b_low * bass_b
    )

def beat_drift(c):
    a = np.asarray(
        grids[c["outgoingAudioId"]]["beats"]
    )

    b = np.asarray(
        grids[c["incomingAudioId"]]["beats"]
    )

    ai = np.argmin(abs(a - c["outgoingStart"]))
    bi = np.argmin(abs(b - c["incomingStart"]))

    aa = a[ai:ai + 33] - a[ai]
    bb = b[bi:bi + 33] - b[bi]

    if len(aa) != 33 or len(bb) != 33:
        return None

    if abs(aa[-1] - c["transitionSeconds"]) > 0.05:
        return None

    incoming_duration = (
        c["incomingEnd"] - c["incomingStart"]
    )

    if abs(bb[-1] - incoming_duration) > 0.05:
        return None

    errors = abs(
        aa - bb * c["incomingTimeRatio"]
    ) * 1000

    return {
        "medianMs": round(float(np.median(errors)), 3),
        "p95Ms": round(float(np.percentile(errors, 95)), 3),
        "maxMs": round(float(np.max(errors)), 3),
    }

def edge_fades(audio):
    audio = audio.copy()
    n = min(sample(0.08), len(audio) // 2)

    if n:
        audio[:n] *= np.linspace(0, 1, n)[:, None]
        audio[-n:] *= np.linspace(1, 0, n)[:, None]

    return audio

manifest = []

for rank, c in enumerate(candidates[:TOP_N], 1):
    a = load(c["outgoingAudioId"])
    b = load(c["incomingAudioId"])

    a0 = sample(c["outgoingStart"])
    a1 = sample(c["outgoingEnd"])

    b0 = sample(c["incomingStart"])
    b1 = sample(c["incomingEnd"])

    assert 0 <= a0 < a1 <= len(a)
    assert 0 <= b0 < b1 <= len(b)

    ratio = c["incomingTimeRatio"]

    before = a[max(0, a0 - sample(CONTEXT)):a0]
    a_mix = a[a0:a1]

    # Stretch the incoming overlap and continuation
    # together to avoid a tempo jump after the mix.
    b_context_end = min(
        len(b),
        b1 + sample(CONTEXT / ratio)
    )

    b_full = stretch(
        b[b0:b_context_end],
        ratio
    )

    expected = round(
        (b_context_end - b0) * ratio
    )

    b_full = fit_length(b_full, expected)

    n = len(a_mix)

    assert len(b_full) >= n

    b_mix = b_full[:n]
    after = b_full[n:]

    drift = beat_drift(c)

    print(f"\n===== CANDIDATE #{rank} =====")
    print("Score:", c["score"])
    print("Beat drift:", drift)

    for mode in ["smooth", "bass_swap"]:
        overlap = crossfade(a_mix, b_mix, mode)

        audio = np.concatenate([
            before,
            overlap,
            after
        ], axis=0)

        audio = edge_fades(audio)

        peak_before = float(np.max(abs(audio)))

        # Prevent sample clipping without
        # independently boosting quiet sections.
        gain = min(1.0, 0.95 / max(peak_before, 1e-9))
        audio *= gain

        assert np.isfinite(audio).all()
        assert np.max(abs(audio)) <= 0.951

        name = f"{rank:02d}_{mode}.wav"
        path = OUTPUT / name

        sf.write(path, audio, SR, subtype="PCM_24")

        info = sf.info(path)

        entry = {
            "rank": rank,
            "mode": mode,
            "file": name,
            "candidate": c,
            "duration": info.duration,
            "overlapStartsAt": len(before) / SR,
            "overlapEndsAt": (len(before) + n) / SR,
            "peakBeforeGain": peak_before,
            "appliedGain": gain,
            "beatDrift": drift,
            "status": "EXPERIMENTAL",
        }

        manifest.append(entry)

        print(
            name,
            "| Duration:", round(info.duration, 3),
            "| Peak:", round(float(np.max(abs(audio))), 4)
        )

(OUTPUT / "manifest.json").write_text(
    json.dumps(manifest, indent=2, allow_nan=False)
)

print("\n===== AUTOMIX RENDER COMPLETE =====")
print("Previews generated:", len(manifest))
print("Saved:", OUTPUT)
print("Production modified: NO")
