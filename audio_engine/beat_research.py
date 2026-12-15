import json
import time

import librosa
import numpy as np

from audio_engine.analyze import (
    INPUT, SUPPORTED, SR, fingerprint
)

HOPS = [512, 256, 128, 64]

OUTPUT = INPUT.parent / "beat_research"
OUTPUT.mkdir(parents=True, exist_ok=True)


def analyze_grid(y, sr, hop):
    start = time.perf_counter()

    onset = librosa.onset.onset_strength(
        y=y,
        sr=sr,
        hop_length=hop
    )

    tempo, frames = librosa.beat.beat_track(
        onset_envelope=onset,
        sr=sr,
        hop_length=hop
    )

    tempo = float(np.asarray(tempo).reshape(-1)[0])

    beats = librosa.frames_to_time(
        frames,
        sr=sr,
        hop_length=hop
    )

    intervals = np.diff(beats)

    if len(intervals) < 32:
        raise ValueError("Insufficient detected beats")

    median = np.median(intervals)
    deviation = np.abs(intervals - median)

    local_tempos = [
        60 * 32 / (beats[i+32] - beats[i])
        for i in range(0, len(beats)-32, 32)
    ]

    result = {
        "hopLength": hop,
        "resolutionMs": round(1000*hop/sr, 4),
        "estimatedBpm": round(tempo, 4),
        "intervalBpm": round(float(60/median), 4),
        "spanBpm": round(float(
            60*(len(beats)-1)/(beats[-1]-beats[0])
        ), 4),
        "medianLocalBpm": round(float(
            np.median(local_tempos)
        ), 4),
        "localBpmStd": round(float(
            np.std(local_tempos)
        ), 4),
        "beatCount": len(beats),
        "firstBeat": round(float(beats[0]), 5),
        "lastBeat": round(float(beats[-1]), 5),
        "intervalStdMs": round(float(
            np.std(intervals)*1000
        ), 4),
        "p95DeviationMs": round(float(
            np.percentile(deviation,95)*1000
        ), 4),
        "within25msPct": round(float(
            np.mean(deviation<=.025)*100
        ), 2),
        "within50msPct": round(float(
            np.mean(deviation<=.05)*100
        ), 2),
        "runtime": round(time.perf_counter()-start, 3),
        "beats": np.round(beats,6).tolist()
    }

    assert np.all(np.diff(beats)>0)
    assert beats[0]>=0
    assert beats[-1]<=len(y)/sr

    return result


def main():
    files = sorted(
        p for p in INPUT.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED
    )

    results = []

    for path in files:
        print("\n" + "="*75)
        print(path.name)

        y,sr = librosa.load(
            path,sr=SR,mono=True
        )

        track = {
            "filename":path.name,
            "audioId":fingerprint(path),
            "duration":len(y)/sr,
            "variants":[]
        }

        print(
            f"{'Hop':>5} {'BPM':>9} {'Local':>9} "
            f"{'Beats':>6} {'P95 ms':>9} "
            f"{'25ms %':>8} {'Runtime':>9}"
        )

        for hop in HOPS:
            r = analyze_grid(y,sr,hop)

            track["variants"].append(r)

            print(
                f"{hop:>5} "
                f"{r['spanBpm']:>9.3f} "
                f"{r['medianLocalBpm']:>9.3f} "
                f"{r['beatCount']:>6} "
                f"{r['p95DeviationMs']:>9.3f} "
                f"{r['within25msPct']:>8.2f} "
                f"{r['runtime']:>8.3f}s",
                flush=True
            )

        if path.name=="test_120bpm.wav":
            print("\nSYNTHETIC GROUND TRUTH: 120 BPM")

            truth=np.arange(.5,30,.5)

            for r in track["variants"]:
                beats=np.asarray(r["beats"])

                distances=np.min(
                    np.abs(beats[:,None]-truth[None,:]),
                    axis=1
                )

                truth_distances=np.min(
                    np.abs(truth[:,None]-beats[None,:]),
                    axis=1
                )

                r["syntheticValidation"]={
                    "bpmError":abs(r["spanBpm"]-120),
                    "medianTimingErrorMs":float(
                        np.median(distances)*1000
                    ),
                    "p95TimingErrorMs":float(
                        np.percentile(distances,95)*1000
                    ),
                    "precision50ms":float(
                        np.mean(distances<=.05)
                    ),
                    "recall50ms":float(
                        np.mean(truth_distances<=.05)
                    )
                }

                print(
                    r["hopLength"],
                    json.dumps(
                        r["syntheticValidation"]
                    )
                )

        results.append(track)

    destination=OUTPUT/"resolution_benchmark.json"

    destination.write_text(
        json.dumps(results,indent=2,allow_nan=False)
    )

    print("\nSaved:",destination)
    print("Tracks:",len(results))
    print("Configurations:",len(results)*len(HOPS))
    print("Production modified: NO")
    print("V9.2A BENCHMARK COMPLETE")


if __name__=="__main__":
    main()
