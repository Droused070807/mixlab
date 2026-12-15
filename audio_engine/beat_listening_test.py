import json
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "research/audio"
SOURCE = AUDIO / "beat_research/pretrained_beat_benchmark.json"
OUTPUT = AUDIO / "previews/beat_validation"

OUTPUT.mkdir(parents=True, exist_ok=True)

results = json.loads(SOURCE.read_text())


def render(audio, sr, beats, downbeats, start, length=24):
    start_sample = int(round(start * sr))
    end_sample = min(
        len(audio),
        start_sample + int(length * sr)
    )

    segment = audio[start_sample:end_sample].copy()
    segment *= 0.65

    click_length = int(sr * 0.045)
    t = np.arange(click_length) / sr
    envelope = np.exp(-t * 100)

    downbeats = np.asarray(downbeats)

    for beat in beats:
        index = int(round(beat * sr)) - start_sample

        if index < 0 or index >= len(segment):
            continue

        is_downbeat = (
            len(downbeats) > 0
            and np.min(abs(downbeats - beat)) < 0.025
        )

        frequency = 1800 if is_downbeat else 900
        amplitude = 0.30 if is_downbeat else 0.17

        click = (
            np.sin(2 * np.pi * frequency * t)
            * envelope
            * amplitude
        )

        n = min(click_length, len(segment) - index)

        segment[index:index+n] += click[:n, None]

    peak = np.max(np.abs(segment))

    if peak > 0.98:
        segment *= 0.98 / peak

    return segment


for result in results:
    if result["filename"] == "test_120bpm.wav":
        continue

    path = AUDIO / "input" / result["filename"]

    audio, sr = sf.read(
        str(path),
        dtype="float32",
        always_2d=True
    )

    duration = len(audio) / sr

    baseline_path = (
        AUDIO / "analysis"
        / (result["audioId"] + ".json")
    )

    baseline = json.loads(baseline_path.read_text())

    sections = {
        "intro": 0,
        "middle": max(0, duration / 2 - 12),
        "outro": max(0, duration - 24)
    }

    for label, start in sections.items():
        variants = {
            "AI": (
                result["beats"],
                result["downbeats"]
            ),
            "LIBROSA": (
                baseline["beats"],
                []
            )
        }

        for name, (beats, downbeats) in variants.items():
            preview = render(
                audio, sr, beats, downbeats, start
            )

            destination = OUTPUT / (
                f"{path.stem} - {label} - {name}.wav"
            )

            sf.write(
                str(destination),
                preview,
                sr,
                subtype="PCM_16"
            )

            print("Created:", destination.name)

print("\nLISTENING PREVIEWS READY")
print("Production modified: NO")
