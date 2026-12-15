import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/audio/beat_research"
INPUT = ROOT / "research/audio/input"
STEMS = ROOT / "research/audio/stems/v1"
OUTPUT = ROOT / "research/audio/previews/automix_v2"

OUTPUT.mkdir(parents=True, exist_ok=True)

SR = 44100
CONTEXT = 10
NAMES = ["drums", "bass", "other", "vocals"]

analysis = json.loads(
    (BASE / "stem_analysis.json").read_text()
)

library = {}

for p in INPUT.glob("*.mp3"):
    audio_id = hashlib.sha256(p.read_bytes()).hexdigest()
    library[audio_id] = p

cache = {}

def sample(t):
    return int(round(t * SR))

def load(audio_id):
    if audio_id in cache:
        return cache[audio_id]

    path = library[audio_id]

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
    ).reshape(-1, 2).copy()

    stems = {}

    for name in NAMES:
        audio, rate = sf.read(
            STEMS / path.stem / f"{name}.wav",
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert audio.shape[1] == 2
        assert np.isfinite(audio).all()

        stems[name] = audio

    lengths = [
        len(original),
        *[len(v) for v in stems.values()]
    ]

    assert max(lengths) - min(lengths) <= sample(.02)

    n = min(lengths)

    original = original[:n]
    stems = {k: v[:n] for k, v in stems.items()}

    stems["residual"] = original - sum(stems.values())

    cache[audio_id] = {
        "original": original,
        "stems": stems
    }

    return cache[audio_id]

def stretch(audio, ratio):
    if abs(ratio - 1) < 0.00001:
        return audio.copy()

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "input.wav"
        dst = Path(tmp) / "output.wav"

        sf.write(src, audio, SR, subtype="FLOAT")

        subprocess.run([
            "rubberband",
            "--fine",
            "--time", str(ratio),
            str(src),
            str(dst)
        ], check=True, capture_output=True)

        result, rate = sf.read(
            dst,
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert np.isfinite(result).all()

        return result

def fit(audio, length):
    error = len(audio) - length

    assert abs(error) <= sample(.05), (
        f"Stretch length mismatch: {error}"
    )

    if error >= 0:
        return audio[:length]

    return np.pad(audio, ((0, -error), (0, 0)))

def envelope(x, start, end):
    progress = np.clip(
        (x - start) / (end - start),
        0, 1
    )

    return (
        np.cos(progress * np.pi / 2),
        np.sin(progress * np.pi / 2)
    )

def edge_fades(audio):
    n = min(sample(.08), len(audio) // 2)

    audio[:n] *= np.linspace(0, 1, n)[:, None]
    audio[-n:] *= np.linspace(1, 0, n)[:, None]

    return audio

manifest = []

for row in analysis["transitions"][:5]:
    rank = row["rank"]
    c = row["candidate"]

    a = load(c["outgoingAudioId"])
    b = load(c["incomingAudioId"])

    a0 = sample(c["outgoingStart"])
    a1 = sample(c["outgoingEnd"])

    b0 = sample(c["incomingStart"])
    b1 = sample(c["incomingEnd"])

    assert 0 <= a0 < a1 <= len(a["original"])
    assert 0 <= b0 < b1 <= len(b["original"])

    ratio = c["incomingTimeRatio"]
    n = a1 - a0

    x = np.linspace(0, 1, n)[:, None]

    before = a["original"][
        max(0, a0 - sample(CONTEXT)):a0
    ]

    b_end = min(
        len(b["original"]),
        b1 + sample(CONTEXT / ratio)
    )

    expected = round((b_end - b0) * ratio)

    b_original = fit(
        stretch(b["original"][b0:b_end], ratio),
        expected
    )

    incoming = {}

    for name in NAMES:
        incoming[name] = fit(
            stretch(b["stems"][name][b0:b_end], ratio),
            expected
        )

    # Recompute the residual after stretching.
    incoming["residual"] = (
        b_original - sum(incoming.values())
    )

    assert len(b_original) >= n

    drum_db = row["drumDifferenceDb"]

    # Delay drum removal when incoming drums are weak.
    if drum_db < -8:
        drum_window = (.65, 1.0)
    elif drum_db > 8:
        drum_window = (.15, .65)
    else:
        drum_window = (.30, .85)

    incoming_vocal_activity = row[
        "incomingFeatures"
    ]["stems"]["vocals"]["activityPct"]

    outgoing_vocal_activity = row[
        "outgoingFeatures"
    ]["stems"]["vocals"]["activityPct"]

    if incoming_vocal_activity < 5:
        vocal_window = (.60, 1.0)
    elif outgoing_vocal_activity < 5:
        vocal_window = (.10, .55)
    else:
        vocal_window = (.35, .65)

    windows = {
        "drums": drum_window,
        "bass": (.375, .625),
        "other": (.0, 1.0),
        "vocals": vocal_window,
        "residual": (.0, 1.0)
    }

    overlap = np.zeros(
        (n, 2), dtype=np.float64
    )

    for name, (start, end) in windows.items():
        ga, gb = envelope(x, start, end)

        outgoing = a["stems"][name][a0:a1]

        overlap += (
            outgoing * ga
            + incoming[name][:n] * gb
        )

    # Check continuity against the original recordings.
    start_error = float(np.max(abs(
        overlap[0] - a["original"][a0]
    )))

    end_error = float(np.max(abs(
        overlap[-1] - b_original[n - 1]
    )))

    assert start_error < .00001
    assert end_error < .00001

    audio = np.concatenate([
        before,
        overlap,
        b_original[n:]
    ], axis=0)

    audio = edge_fades(audio)

    peak_before = float(np.max(abs(audio)))
    gain = min(1.0, .95 / max(peak_before, 1e-9))

    audio *= gain

    assert np.isfinite(audio).all()
    assert np.max(abs(audio)) <= .951

    name = f"{rank:02d}_adaptive_stems.wav"
    path = OUTPUT / name

    sf.write(path, audio, SR, subtype="PCM_24")

    entry = {
        "rank": rank,
        "file": name,
        "candidate": c,
        "drumDifferenceDb": drum_db,
        "windows": windows,
        "duration": len(audio) / SR,
        "overlapStartsAt": len(before) / SR,
        "overlapEndsAt": (len(before) + n) / SR,
        "startError": start_error,
        "endError": end_error,
        "peakBeforeGain": peak_before,
        "appliedGain": gain,
        "status": "EXPERIMENTAL"
    }

    manifest.append(entry)

    print(f"\n===== CANDIDATE #{rank} =====")
    print("Drum difference:", round(drum_db, 2), "dB")
    print("Drum envelope:", drum_window)
    print("Vocal envelope:", vocal_window)
    print("Boundary errors:", start_error, end_error)
    print("Duration:", round(len(audio) / SR, 3))
    print("Peak:", round(float(np.max(abs(audio))), 4))
    print("Saved:", name)

(OUTPUT / "manifest.json").write_text(
    json.dumps(manifest, indent=2, allow_nan=False)
)

print("\n===== AUTOMIX V2 COMPLETE =====")
print("Previews generated:", len(manifest))
print("Production modified: NO")
