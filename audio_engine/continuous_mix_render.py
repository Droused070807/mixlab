import json
import hashlib
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
OUTPUT = ROOT / "previews/continuous_mix_v1"

SR = 44100
RECOVERY_SECONDS = 12

source = BASE / "continuous_mix_plan.json"
plan = json.loads(source.read_text())

assert plan["version"] == "9.8a"

assert hashlib.sha256(
    (BASE / "transition_intelligence.json").read_bytes()
).hexdigest() == plan["sourceSha256"]

OUTPUT.mkdir(parents=True, exist_ok=True)

def sample(t):
    return round(t * SR)

def fingerprint(path):
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)

    return h.hexdigest()

def decode(filename, audio_id):
    path = ROOT / "input" / filename

    assert fingerprint(path) == audio_id

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(path),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    audio = np.frombuffer(
        raw, dtype="<f4"
    ).reshape(-1, 2).copy()

    assert len(audio) > 0
    assert np.isfinite(audio).all()

    return audio

def fit(audio, expected):
    difference = expected - len(audio)

    assert abs(difference) <= sample(.05)

    if difference > 0:
        audio = np.pad(
            audio, ((0, difference), (0, 0))
        )

    return audio[:expected]

def stretch_with_recovery(
    audio, overlap_samples, target_samples
):
    ratio = target_samples / overlap_samples

    assert abs(ratio - 1) <= .061

    if abs(ratio - 1) < 1e-7:
        return audio.copy(), 0

    recovery = min(
        sample(RECOVERY_SECONDS),
        len(audio) - overlap_samples
    )

    assert recovery >= sample(6)

    # Source-to-output sample map.
    # Preserve the approved overlap ratio,
    # then gradually return to native tempo.

    points = [
        (0, 0),
        (overlap_samples, target_samples)
    ]

    for i in range(1, 25):
        u = i / 24
        x = round(recovery * u)

        # Integral of a linearly recovering
        # time-stretch ratio.
        y = recovery * (
            ratio*u
            + .5*(1-ratio)*u*u
        )

        points.append((
            overlap_samples + x,
            target_samples + round(y)
        ))

    recovery_end = points[-1][1]

    expected = (
        recovery_end
        + len(audio)
        - overlap_samples
        - recovery
    )

    if points[-1][0] < len(audio):
        points.append((len(audio), expected))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        inp = tmp / "input.wav"
        out = tmp / "output.wav"
        mapping = tmp / "timemap.txt"

        sf.write(
            inp, audio, SR,
            subtype="FLOAT"
        )

        mapping.write_text(
            "\n".join(
                f"{a} {b}" for a,b in points
            ) + "\n"
        )

        subprocess.run([
            "rubberband",
            "--fine",
            "--time", str(expected/len(audio)),
            "--timemap", str(mapping),
            str(inp),
            str(out)
        ], check=True)

        result, rate = sf.read(
            out, dtype="float32"
        )

    assert rate == SR
    assert result.ndim == 2
    assert result.shape[1] == 2
    assert np.isfinite(result).all()

    return fit(result, expected), recovery

if __package__:
    from .preview_dsp import blend
else:
    from preview_dsp import blend

edges = plan["transitions"]

assert edges
assert all(
    r["status"] == "LISTENER_APPROVED"
    for r in edges
)

ids = [edges[0]["candidate"]["outgoingAudioId"]]

ids += [
    r["candidate"]["incomingAudioId"]
    for r in edges
]

assert len(ids) == len(set(ids))

first = edges[0]["candidate"]

current = decode(
    first["outgoing"],
    first["outgoingAudioId"]
)

# Mapping of the current track's native
# source samples to its rendered samples.
native_origin = 0
rendered_offset = 0
native_recovery_end = 0

chunks = []
timeline = []
cursor = 0
total_samples = 0

def append(audio):
    global total_samples

    assert np.isfinite(audio).all()

    chunks.append(audio)
    total_samples += len(audio)

for i, row in enumerate(edges):

    c = row["candidate"]

    if i:
        previous = edges[i-1]["candidate"]

        assert (
            previous["incomingAudioId"]
            == c["outgoingAudioId"]
        )

    native_start = sample(c["outgoingStart"])
    native_end = sample(c["outgoingEnd"])

    # A later transition must begin after
    # the previous tempo recovery is complete.
    assert native_start >= native_recovery_end

    a0 = (
        native_start
        - native_origin
        + rendered_offset
    )

    a1 = (
        native_end
        - native_origin
        + rendered_offset
    )

    assert cursor <= a0 < a1 <= len(current)

    append(current[cursor:a0].copy())

    overlap_start = total_samples

    outgoing = current[a0:a1]

    incoming = decode(
        c["incoming"],
        c["incomingAudioId"]
    )

    b0 = sample(c["incomingStart"])
    b1 = sample(c["incomingEnd"])

    assert 0 <= b0 < b1 <= len(incoming)

    incoming_native = incoming[b0:]

    native_overlap = b1-b0

    ratio = len(outgoing)/native_overlap

    assert abs(
        ratio-c["incomingTimeRatio"]
    ) < .001

    prepared, recovery = stretch_with_recovery(
        incoming_native,
        native_overlap,
        len(outgoing)
    )

    assert len(prepared) >= len(outgoing)

    mixed = blend(
        outgoing,
        prepared[:len(outgoing)],
        row["technique"]
    )

    append(mixed)

    overlap_end = total_samples

    timeline.append({
        "transition": i+1,
        "outgoing": c["outgoing"],
        "incoming": c["incoming"],
        "technique": row["technique"],
        "candidateId": row["candidateId"],
        "listenerRatings": row["ratings"],
        "mixStartSeconds": overlap_start/SR,
        "mixEndSeconds": overlap_end/SR,
        "outgoingStart": c["outgoingStart"],
        "outgoingEnd": c["outgoingEnd"],
        "incomingStart": c["incomingStart"],
        "incomingEnd": c["incomingEnd"],
        "stretchRatio": ratio,
        "recoverySourceSeconds": recovery/SR
    })

    print(
        f"PASS transition {i+1}/{len(edges)}",
        "|", row["technique"],
        "| Mix position:",
        round(overlap_start/SR, 2),
        "->", round(overlap_end/SR, 2),
        "| Recovery:", recovery/SR,
        flush=True
    )

    # Continue from the same incoming audio
    # used in the overlap, without re-decoding
    # or restarting playback.
    current = prepared
    cursor = len(outgoing)

    native_origin = b0

    rendered_offset = (
        len(prepared)-len(incoming_native)
    )

    native_recovery_end = b1+recovery

append(current[cursor:].copy())

mix = np.concatenate(chunks, axis=0)

assert len(mix) == total_samples
assert np.isfinite(mix).all()

fade = sample(.08)

mix[:fade] *= np.linspace(
    0, 1, fade
)[:, None]

mix[-fade:] *= np.linspace(
    1, 0, fade
)[:, None]

peak = float(np.max(np.abs(mix)))

assert peak > 0

gain = min(1., .95/peak)

mix *= gain

dest = OUTPUT / "MixLab_DJ_Set_001.wav"

sf.write(
    dest, mix, SR,
    subtype="PCM_24"
)

# Validate the exported file in blocks.
verified_samples = 0
verified_peak = 0.

with sf.SoundFile(dest) as f:

    assert f.samplerate == SR
    assert f.channels == 2
    assert len(f) == len(mix)

    for block in f.blocks(
        blocksize=65536,
        dtype="float32"
    ):
        assert np.isfinite(block).all()

        verified_samples += len(block)

        verified_peak = max(
            verified_peak,
            float(np.max(np.abs(block)))
        )

assert verified_samples == len(mix)
assert verified_peak <= .951

duration = len(mix)/SR

manifest = {
    "version": "9.8b",
    "status": "EXPERIMENTAL_CONTINUOUS_MIX",
    "sourceSha256": fingerprint(source),
    "file": str(dest),
    "sha256": fingerprint(dest),
    "tracks": plan["tracks"],
    "timeline": timeline,
    "duration": duration,
    "sampleRate": SR,
    "channels": 2,
    "peak": verified_peak,
    "appliedGain": gain,
    "audioValidation": "PASS",
    "listeningValidation": "PENDING"
}

(OUTPUT / "manifest.json").write_text(
    json.dumps(
        manifest,
        indent=2,
        allow_nan=False
    )
)

print("\n===== CONTINUOUS DJ SET COMPLETE =====")
print("Tracks:", len(plan["tracks"]))
print("Transitions:", len(timeline))
print("Duration:", round(duration/60, 2), "minutes")
print("Peak:", round(verified_peak, 6))
print("Audio validation: PASS")
print("File:", dest)
print("Production modified: NO")

print("\n===== LISTENING TIMESTAMPS =====")

for t in timeline:
    seconds = t["mixStartSeconds"]

    print(
        f"Transition {t['transition']}:",
        f"{int(seconds//60)}:{seconds%60:05.2f}",
        "|", t["technique"]
    )
