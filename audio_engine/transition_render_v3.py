import json
import hashlib
import random
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
INPUT = ROOT / "input"
OUTPUT = ROOT / "previews/automix_v3"

SR = 44100
CONTEXT = 10
SEED = 42

source = BASE / "transition_ranking_v3.json"
data = json.loads(source.read_text())

OUTPUT.mkdir(parents=True, exist_ok=True)

def sample(t):
    return int(round(t*SR))

def fingerprint(path):
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024*1024), b""
        ):
            h.update(chunk)

    return h.hexdigest()

def decode(path, aid):
    assert fingerprint(path) == aid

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
    ).reshape(-1, 2)

    assert len(audio) > 0
    assert np.isfinite(audio).all()

    return audio

if __package__:
    from .preview_dsp import stretch
else:
    from preview_dsp import stretch

def render(c, dest):
    a = decode(
        INPUT / c["outgoing"],
        c["outgoingAudioId"]
    )

    b = decode(
        INPUT / c["incoming"],
        c["incomingAudioId"]
    )

    a0 = sample(c["outgoingStart"])
    a1 = sample(c["outgoingEnd"])

    b0 = sample(c["incomingStart"])
    b1 = sample(c["incomingEnd"])

    assert 0 <= a0 < a1 <= len(a)
    assert 0 <= b0 < b1 <= len(b)

    n = a1-a0
    ratio = n/(b1-b0)

    assert abs(ratio-1) <= .0601

    pre = a[max(0, a0-sample(CONTEXT)):a0]

    outgoing = a[a0:a1]

    # Stretch the overlap and continuation together
    # to avoid a discontinuity at the transition end.
    b_end = min(
        len(b),
        b1+sample(CONTEXT/ratio)
    )

    incoming = stretch(
        b[b0:b_end], ratio
    )

    assert len(incoming) >= n

    overlap = incoming[:n]
    post = incoming[n:]

    x = np.linspace(
        0, 1, n,
        dtype=np.float32
    )[:, None]

    ga = np.cos(x*np.pi/2)
    gb = np.sin(x*np.pi/2)

    mixed = outgoing*ga + overlap*gb

    start_error = float(np.max(
        abs(mixed[0]-outgoing[0])
    ))

    end_error = float(np.max(
        abs(mixed[-1]-overlap[-1])
    ))

    assert start_error < 1e-5
    assert end_error < 1e-5

    audio = np.concatenate([
        pre, mixed, post
    ], axis=0)

    assert np.isfinite(audio).all()

    # Fade preview boundaries only.
    edge = min(sample(.08), len(audio)//2)

    ramp = np.linspace(
        0, 1, edge,
        dtype=np.float32
    )[:, None]

    audio[:edge] *= ramp
    audio[-edge:] *= ramp[::-1]

    peak = float(np.max(abs(audio)))

    assert peak > 0

    gain = min(1., .95/peak)
    audio *= gain

    sf.write(
        dest, audio, SR,
        subtype="PCM_24"
    )

    saved, rate = sf.read(
        dest,
        dtype="float32",
        always_2d=True
    )

    assert rate == SR
    assert saved.shape == audio.shape
    assert np.isfinite(saved).all()
    assert np.max(abs(saved)) <= .95001

    return {
        "duration": len(audio)/SR,
        "overlapStartsAt": len(pre)/SR,
        "overlapEndsAt": (len(pre)+n)/SR,
        "transitionSeconds": n/SR,
        "incomingTimeRatio": ratio,
        "peakBeforeGain": peak,
        "appliedGain": gain,
        "peakAfterGain": float(
            np.max(abs(saved))
        ),
        "startError": start_error,
        "endError": end_error,
        "sha256": fingerprint(dest)
    }


def main():
    selection = list(data["listeningSelection"])

    assert len(selection) == 18

    random.Random(SEED).shuffle(selection)

    manifest = []
    failures = []

    for i, entry in enumerate(selection, 1):
        c = entry["candidate"]
        name = f"Mix_{i:02d}.wav"
        dest = OUTPUT / name

        print(
            f"Rendering {i}/{len(selection)}"
            f" | {name}",
            flush=True
        )

        try:
            metrics = render(c, dest)

            manifest.append({
                "file": name,
                "candidateId": c["candidateId"],
                "reason": entry["reason"],
                "candidate": c,
                "renderMode": "SMOOTH",
                "metrics": metrics,
                "status": "PASS"
            })

            print(
                f"  PASS | "
                f"{metrics['duration']:.2f}s"
                f" | Peak "
                f"{metrics['peakAfterGain']:.4f}"
            )

        except Exception as exc:
            failures.append({
                "file": name,
                "candidateId": c["candidateId"],
                "error": str(exc)
            })

            print("  FAILED:", repr(exc))

    key = BASE / "automix_v3_blind_key.json"

    key.write_text(json.dumps({
        "version": "9.3f.2",
        "status": "RESEARCH_ONLY",
        "seed": SEED,
        "sourceSha256": fingerprint(source),
        "renders": manifest,
        "failures": failures
    }, indent=2, allow_nan=False))

    # Listening sheet deliberately excludes scores,
    # song identities, rankings and selection reasons.
    sheet = OUTPUT / "LISTENING_SHEET.txt"

    sheet.write_text(
        "AUTOMIX V3 - BLIND LISTENING TEST\n\n"
        "Rate each mix from 1 to 5:\n"
        "1 = Bad\n"
        "2 = Rough\n"
        "3 = Okay\n"
        "4 = Good\n"
        "5 = Seamless\n\n"
        + "\n".join(
            f"{r['file']}: "
            for r in manifest
        )
        + "\n\nFavorite:\nNotes:\n"
    )

    print("\n===== AUTOMIX V3 RENDER COMPLETE =====")
    print("Requested:", len(selection))
    print("Successful:", len(manifest))
    print("Failed:", len(failures))
    print("Listening folder:", OUTPUT)
    print("Blind key saved separately")
    print("Production modified: NO")

    assert not failures, "Review failed renders"

if __name__ == "__main__":
    main()
