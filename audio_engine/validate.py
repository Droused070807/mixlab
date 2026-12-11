import json
from pathlib import Path

import numpy as np

from audio_engine.analyze import (
    INPUT, OUTPUT, VERSION, fingerprint
)


def validate(result):
    duration = result["duration"]
    beats = np.asarray(result["beats"])
    waveform = result["waveform"]
    features = result["features"]

    assert result["version"] == VERSION
    assert duration > 0
    assert len(beats) > 0
    assert np.all(np.isfinite(beats))
    assert np.all(np.diff(beats) > 0)
    assert beats[0] >= 0
    assert beats[-1] <= duration
    assert len(beats) == result["tempo"]["beatCount"]

    source = INPUT / result["filename"]
    assert source.is_file()
    assert fingerprint(source) == result["audioId"]

    lo = np.asarray(waveform["min"])
    hi = np.asarray(waveform["max"])
    rms = np.asarray(waveform["rms"])
    starts = np.asarray(waveform["startSeconds"])

    assert len(lo) == len(hi) == len(rms) == len(starts)
    assert len(lo) == 1800
    assert np.all(np.isfinite([lo, hi, rms, starts]))
    assert np.all(lo <= hi)
    assert np.all(rms >= 0)
    assert starts[0] == 0
    assert np.all(np.diff(starts) > 0)
    assert starts[-1] < duration

    frame_count = len(features["rms"])

    for name in [
        "rms", "spectralCentroid", "onsetStrength"
    ]:
        arr = np.asarray(features[name])
        assert len(arr) == frame_count, name
        assert np.all(np.isfinite(arr)), name
        assert np.all(arr >= 0), name

    bands = []

    for name, data in features["frequencyBands"].items():
        arr = np.asarray(data)
        assert len(arr) == frame_count, name
        assert np.all(np.isfinite(arr)), name
        assert np.all((arr >= 0) & (arr <= 1)), name
        bands.append(arr)

    assert np.all(np.sum(bands, axis=0) <= 1.0001)

    intervals = np.diff(beats)

    median = np.median(intervals)
    deviation = np.abs(intervals - median)

    print("Integrity: PASS")
    print("Waveform bins:", len(lo))
    print("Feature frames:", frame_count)
    print("Beat intervals:", len(intervals))

    print("Median interval:",
          round(median * 1000, 2), "ms")

    print("95th percentile deviation:",
          round(np.percentile(deviation, 95) * 1000, 2),
          "ms")

    print("Intervals within 50ms:",
          round(100 * np.mean(deviation <= 0.05), 2),
          "%")

    print("\nLOCAL TEMPO BY 32-BEAT WINDOW")

    local_tempos = []

    for i in range(0, len(beats) - 32, 32):
        span = beats[i + 32] - beats[i]
        bpm = 60 * 32 / span
        local_tempos.append(bpm)

        print(
            f"{beats[i]:7.2f}s - "
            f"{beats[i+32]:7.2f}s | "
            f"{bpm:.3f} BPM"
        )

    if local_tempos:
        print("\nLocal tempo range:",
              round(min(local_tempos), 3),
              "to",
              round(max(local_tempos), 3))

        print("Median local BPM:",
              round(float(np.median(local_tempos)), 3))


def main():
    files = sorted(OUTPUT.glob("*.json"))

    assert files, "No analysis files found"

    passed = 0

    for path in files:
        result = json.loads(path.read_text())

        print("\n" + "=" * 60)
        print(result["artist"], "-", result["title"])

        assert path.stem == result["audioId"]

        validate(result)
        passed += 1

    print(f"\nV9.1B VALIDATION: {passed}/{len(files)} PASSED")


if __name__ == "__main__":
    main()
