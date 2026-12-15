import json
import numpy as np

from audio_engine.analyze import OUTPUT

DEST = OUTPUT.parent / "beat_research"
DEST.mkdir(parents=True, exist_ok=True)


def normalize(x):
    x = np.asarray(x, dtype=float)
    lo, hi = np.percentile(x, [5, 95])

    if hi - lo < 1e-8:
        return np.zeros_like(x)

    return np.clip((x-lo)/(hi-lo), 0, 1)


def beat_features(result):
    beats = np.asarray(result["beats"])
    features = result["features"]
    step = features["frameStepSeconds"]

    rms = np.asarray(features["rms"])
    bass = np.asarray(
        features["frequencyBands"]["bass"]
    )
    onset = np.asarray(features["onsetStrength"])

    times = np.arange(len(rms)) * step

    bass_power = bass * rms**2

    rows = []

    for beat in beats:
        mask = (
            (times >= beat-.05)
            & (times <= beat+.10)
        )

        if not np.any(mask):
            rows.append([0, 0, 0])
            continue

        rows.append([
            np.mean(bass_power[mask]),
            np.max(onset[mask]),
            np.mean(rms[mask])
        ])

    rows = np.asarray(rows)

    bass_strength = normalize(rows[:, 0])
    onset_strength = normalize(rows[:, 1])
    energy = normalize(rows[:, 2])

    energy_change = normalize(
        np.abs(np.diff(energy, prepend=energy[0]))
    )

    accent = (
        .45*bass_strength
        + .35*onset_strength
        + .20*energy_change
    )

    return beats, accent


def analyze(result):
    beats, accent = beat_features(result)

    if len(beats) < 32:
        raise ValueError("Insufficient beats")

    phases = []

    for phase in range(4):
        indices = np.arange(phase, len(beats), 4)

        phases.append({
            "phase": phase,
            "score": float(np.mean(accent[indices])),
            "candidateCount": len(indices)
        })

    ranked = sorted(
        phases,
        key=lambda x: x["score"],
        reverse=True
    )

    best = ranked[0]
    margin = best["score"] - ranked[1]["score"]

    # Check whether the preferred phase remains
    # consistent across different song sections.
    windows = []

    for start in range(0, len(beats)-63, 64):
        scores = []

        for phase in range(4):
            indices = np.arange(
                start+phase, start+64, 4
            )
            scores.append(
                float(np.mean(accent[indices]))
            )

        windows.append({
            "start": float(beats[start]),
            "end": float(beats[start+63]),
            "preferredPhase": int(np.argmax(scores)),
            "margin": float(
                sorted(scores)[-1]
                - sorted(scores)[-2]
            )
        })

    agreement = (
        float(np.mean([
            w["preferredPhase"] == best["phase"]
            for w in windows
        ]))
        if windows else 0
    )

    strong_evidence = (
        margin >= .05
        and agreement >= .75
    )

    candidates = beats[best["phase"]::4]

    return {
        "audioId": result["audioId"],
        "title": result["title"],
        "artist": result["artist"],
        "assumedMeter": "4/4",
        "phaseScores": ranked,
        "preferredPhase": best["phase"],
        "scoreMargin": margin,
        "sectionAgreement": agreement,
        "evidence": (
            "stronger_heuristic"
            if strong_evidence
            else "weak_or_ambiguous"
        ),
        "verifiedDownbeats": False,
        "candidateDownbeats": candidates.tolist(),
        "windows": windows
    }


def main():
    results = []

    for path in sorted(OUTPUT.glob("*.json")):
        result = json.loads(path.read_text())
        report = analyze(result)

        results.append(report)

        print("\n" + "="*65)
        print(report["artist"], "-", report["title"])

        print("\nPHASE SCORES")

        for phase in report["phaseScores"]:
            print(
                f"Phase {phase['phase']}: "
                f"{phase['score']:.5f}"
            )

        print("\nPreferred phase:",
              report["preferredPhase"])

        print("Score margin:",
              round(report["scoreMargin"], 5))

        print("Section agreement:",
              round(report["sectionAgreement"]*100, 2),
              "%")

        print("Evidence:", report["evidence"])

        print("Candidate bars:",
              len(report["candidateDownbeats"]))

        print("First 8 candidate downbeats:",
              np.round(
                  report["candidateDownbeats"][:8], 3
              ))

        print("\nSECTION CONSISTENCY")

        for window in report["windows"]:
            print(
                f"{window['start']:7.2f}s - "
                f"{window['end']:7.2f}s | "
                f"Phase {window['preferredPhase']} | "
                f"Margin {window['margin']:.4f}"
            )

    destination = DEST / "downbeat_benchmark.json"

    destination.write_text(json.dumps(
        results, indent=2, allow_nan=False
    ))

    print("\nSaved:", destination)
    print("Tracks:", len(results))
    print("Production modified: NO")
    print("V9.2B DOWNBEAT RESEARCH COMPLETE")


if __name__ == "__main__":
    main()
