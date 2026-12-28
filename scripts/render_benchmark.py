"""Local-only paired rendering. No automatic promotion or audio downloads."""
import argparse
import json
import math
import random
import struct
import time
import wave
from pathlib import Path

from backend import audio_api, advanced_audio, job_worker
from scripts.benchmark_phase2 import evaluate, digest


def metrics(path):
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 2:
            raise ValueError("Expected stereo PCM16")
        rate = w.getframerate()
        frames = w.getnframes()
        if not frames:
            raise ValueError("Empty render")
        peak = total = clipped = count = 0
        windows = []
        while True:
            raw = w.readframes(rate)
            if not raw:
                break
            samples = [v[0] for v in struct.iter_unpack("<h", raw)]
            power = sum(v*v for v in samples)
            peak = max(peak, max(abs(v) for v in samples))
            clipped += sum(abs(v) >= 32767 for v in samples)
            total += power
            count += len(samples)
            windows.append(10*math.log10(max(power/len(samples)/32768**2, 1e-12)))
        return {"seconds": frames/rate, "samplePeakDbFS":20*math.log10(max(peak/32768,1e-6)),
                "rmsDbFS":10*math.log10(max(total/count/32768**2,1e-12)),
                "fullScaleSamples":clipped,"oneSecondRmsDbFS":windows}


def run(manifest, output):
    plans = evaluate(manifest)
    output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(manifest["seed"])
    trials, results = [], []
    for index,row in enumerate(plans["rows"]):
        order = ["baseline","challenger"]
        rng.shuffle(order)
        result = {"a":row["a"],"b":row["b"],"arms":{}}
        trial = {"id":index,"clips":[]}
        for slot,name in enumerate(order):
            entry = row[name]
            arm = dict(entry)
            result["arms"][name] = arm
            if entry["status"] != "planned":
                continue
            filename = f"{index:04d}-{slot+1}.wav"
            path = output / filename
            start = time.perf_counter()
            try:
                prepare = audio_api.prepare_pair if name == "baseline" else advanced_audio.prepare
                paths,cue = prepare(row["a"],row["b"])
                if cue["planId"] != entry["planId"]:
                    raise ValueError("Plan changed")
                job_worker.run_command(["-m","audio_engine.preview",*paths,json.dumps(cue),cue["suggested"],path],90)
                if prepare(row["a"],row["b"])[1]["planId"] != cue["planId"]:
                    raise ValueError("Plan changed during render")
                arm.update(status="rendered",metrics=metrics(path),clip=filename,sha256=digest(path),
                           technique=cue["suggested"],
                           measurementAvailability={"renderedBeatAlignment":"not_measured",
                               "vocalCollision":"not_measured", "bassCollision":"not_measured"})
                trial["clips"].append(filename)
            except Exception as exc:
                path.unlink(missing_ok=True)
                arm.update(status="render_failed",error=type(exc).__name__)
            finally:
                arm["renderSeconds"]=time.perf_counter()-start
        results.append(result)
        if len(trial["clips"]) == 2:
            trials.append(trial)
        else:
            for arm in result["arms"].values():
                if arm.get("clip"):
                    (output / arm["clip"]).unlink(missing_ok=True)
                    arm["artifactRetained"] = False
            trial["clips"].clear()
    for name,data in [("private-results.json",{"rows":results,"scope":"rendered_pcm_metrics",
                         "listenerValidated":False,"rendererRevision":job_worker.RENDER_REVISION}),
                      ("blind-trials.json",{"trials":trials,"choices":["A","B","tie","neither"],
                         "dimension":"overall_preference"})]:
        (output/name).write_text(json.dumps(data,indent=2,allow_nan=False))
    print(f"{len(trials)} complete blind pairs out of {len(results)} attempted")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    if not advanced_audio.enabled():
        p.error("Set MIXLAB_ADVANCED_ENABLED=1")
    run(json.loads(args.manifest.read_text()),args.output)


if __name__=="__main__":
    main()
