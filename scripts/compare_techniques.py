"""Compare four techniques on one frozen cue; no automatic quality claims."""
import argparse
import json
from pathlib import Path
from backend import audio_api, advanced_audio, job_worker
from scripts.render_benchmark import metrics
from scripts.benchmark_phase2 import digest

TECHNIQUES = ("SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP")


def compare(a,b,output,experimental=False):
    prepare=advanced_audio.prepare if experimental else audio_api.prepare_pair
    paths,cue=prepare(a,b)
    output.mkdir(parents=True,exist_ok=False)
    rows=[]
    for technique in TECHNIQUES:
        path=output/(technique+".wav")
        row={"technique":technique}
        try:
            if prepare(a,b)[1]["planId"]!=cue["planId"]:
                raise ValueError("Plan changed")
            stdout=job_worker.run_command(["-m","audio_engine.preview",*paths,
                json.dumps(cue),technique,path,"--diagnostics"],90)
            if prepare(a,b)[1]["planId"]!=cue["planId"]:
                raise ValueError("Plan changed")
            diagnostics=json.loads(stdout.strip().splitlines()[-1])
            row.update(status="rendered",diagnostics=diagnostics,metrics=metrics(path),
                       sha256=digest(path),clip=path.name)
        except Exception as exc:
            path.unlink(missing_ok=True)
            row.update(status="failed",error=type(exc).__name__)
        rows.append(row)
    report={"scope":"same_cue_technique_comparison","planId":cue["planId"],
            "rendererRevision":job_worker.RENDER_REVISION,"rows":rows,
            "recommendedTechnique":None,"listenerValidated":False}
    (output/"comparison.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("output",type=Path)
    p.add_argument("--experimental",action="store_true")
    args=p.parse_args()
    if args.experimental and not advanced_audio.enabled():
        p.error("Set MIXLAB_ADVANCED_ENABLED=1")
    print(json.dumps(compare(args.a,args.b,args.output,args.experimental),indent=2))
