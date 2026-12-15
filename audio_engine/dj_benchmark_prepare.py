import json
import hashlib
import subprocess
from pathlib import Path

ROOT = Path("research/audio")
OUTPUT = ROOT / "benchmarks/chromeo_prospa"

from audio_engine.analyze import analyze

tracks = []

for label, pattern in [
    ("A", "Chromeo - Fancy Footwork*.mp3"),
    ("B", "Prospa - Free Your Mind*.mp3")
]:
    matches = list((ROOT / "input").glob(pattern))

    assert len(matches) == 1, (
        f"Expected one match for {pattern}"
    )

    path = matches[0]

    audio_id = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

    print("\n===== ANALYZING SONG", label, "=====")
    print(path.name, flush=True)

    analyze(path)

    result = json.loads(
        (ROOT / "analysis" / f"{audio_id}.json")
        .read_text()
    )

    tracks.append({
        "label": label,
        "filename": path.name,
        "audioId": audio_id,
        "duration": result["duration"],
        "tempo": result["tempo"]
    })

    print("Duration:", result["duration"])
    print("Tempo:", result["tempo"])

print("\n===== SEPARATING STEMS =====")

subprocess.run([
    ".venv-structure/bin/demucs-mlx",
    "-n", "htdemucs",
    "-o", str(OUTPUT / "stems"),
    "--shifts", "1",
    "--overlap", "0.25",
    "--seed", "42",
    "--batch-size", "1",
    "--write-workers", "1",
    "--prefetch-tracks", "1",
    *[
        str(ROOT / "input" / t["filename"])
        for t in tracks
    ]
], check=True)

for t in tracks:
    directory = (
        OUTPUT / "stems"
        / Path(t["filename"]).stem
    )

    for stem in [
        "drums", "bass", "vocals", "other"
    ]:
        assert (directory / f"{stem}.wav").is_file()

frozen = {}

for name in [
    "local_tempo_research.py",
    "harmonic_intelligence.py",
    "transition_dynamics.py",
    "transition_ranking_v3.py",
    "structure_ranking.py",
    "mixing_technique_research.py"
]:
    path = Path("audio_engine") / name

    frozen[name] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

(OUTPUT / "benchmark.json").write_text(
    json.dumps({
        "version": "9.9a",
        "status": "BENCHMARK_PREPARATION",
        "tracks": tracks,
        "frozenEngineHashes": frozen,
        "humanReferenceSeen": False
    }, indent=2)
)

print("\n===== BENCHMARK PREPARED =====")

for t in tracks:
    print(
        t["label"],
        "|", t["filename"],
        "| BPM:",
        round(t["tempo"]["spanBpm"], 3),
        "| Duration:",
        round(t["duration"], 2)
    )

print("Stem files: 8/8 present")
print("Engine fingerprints saved")
print("Previous research preserved")
print("Production modified: NO")
