"""Local research only. Run with python -m scripts.benchmark_phase2."""
import argparse
import hashlib
import json
import random
import time
from pathlib import Path

from backend import audio_api, advanced_audio
from scripts.benchmark_advanced import timing
from fastapi import HTTPException


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(tracks, limit, seed):
    ids = sorted({t["audioId"] for t in tracks})
    if len(ids) < 2:
        raise ValueError("At least two analyzed recordings required")
    rng = random.Random(seed)
    n = len(ids)
    indices = rng.sample(range(n * (n - 1)), min(limit, n * (n - 1)))
    pairs = []
    for k in indices:
        i, j = divmod(k, n - 1)
        pairs.append([ids[i], ids[j + (j >= i)]])
    used = sorted({x for p in pairs for x in p})
    return {"version": 1, "seed": seed, "pairs": pairs,
            "analysisHashes": {x: digest(audio_api.ANALYSIS / (x + ".json")) for x in used}}


def evaluate(manifest):
    for key, expected in manifest["analysisHashes"].items():
        if not audio_api.ID_PATTERN.fullmatch(key):
            raise ValueError("Invalid recording ID")
        if digest(audio_api.ANALYSIS / (key + ".json")) != expected:
            raise ValueError("Frozen analysis changed: " + key)
    rows = []
    for a, b in manifest["pairs"]:
        if a == b or any(x not in manifest["analysisHashes"] for x in (a,b)):
            raise ValueError("Invalid frozen pair")
        row = {"a": a, "b": b}
        try:
            _, left, _ = advanced_audio.load(a)
            _, right, _ = advanced_audio.load(b)
            grids = (left, right)
        except HTTPException:
            grids = None
        for name, prepare in (("baseline", audio_api.prepare_pair),
                              ("challenger", advanced_audio.prepare)):
            start = time.perf_counter()
            try:
                _, cue = prepare(a,b)
                row[name] = {"status": "planned", "planId": cue["planId"],
                             "timing": timing(cue,*grids) if grids else None}
            except HTTPException as exc:
                row[name] = {"status": "unavailable", "reason": str(exc.detail)}
            row[name]["planningSeconds"] = time.perf_counter() - start
        rows.append(row)
    return {"scope": "source_grid_only", "listenerValidated": False,
            "rows": rows, "summary": summarize(rows)}


def summarize(rows):
    result = {"pairs": len(rows)}
    for name in ("baseline", "challenger"):
        result[name] = {"planned": sum(r[name]["status"] == "planned" for r in rows)}
    deltas = []
    for r in rows:
        a,b = (r[n].get("timing") for n in ("baseline","challenger"))
        if a and b and a["status"] == b["status"] == "comparable":
            deltas.append(b["p95Ms"] - a["p95Ms"])
    result["pairedComparable"] = len(deltas)
    result["meanPairedDriftDeltaMs"] = sum(deltas)/len(deltas) if deltas else None
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["freeze","evaluate"])
    p.add_argument("manifest", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--seed", type=int, default=20261227)
    args = p.parse_args()
    if args.mode == "freeze":
        if not 1 <= args.limit <= 1000:
            p.error("limit must be 1..1000")
        data = freeze(audio_api.library()["tracks"], args.limit, args.seed)
        with args.manifest.open("x") as f:
            json.dump(data,f,indent=2)
    else:
        if not args.output or not advanced_audio.enabled():
            p.error("Require --output and MIXLAB_ADVANCED_ENABLED=1")
        data = evaluate(json.loads(args.manifest.read_text()))
        data["manifestSha256"] = digest(args.manifest)
        with args.output.open("x") as f:
            json.dump(data,f,indent=2,allow_nan=False)
        print(json.dumps(data["summary"],indent=2))


if __name__ == "__main__":
    main()
