"""Fingerprint and analyze one recording using the recovered Beat This! setup."""
import hashlib
import json
import resource
import sys
import time
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import numpy as np
import torch
from beat_this.inference import File2Beats

ROOT = Path(__file__).resolve().parents[3]
source = ROOT / sys.argv[1]
output = ROOT / sys.argv[2]
torch.set_num_threads(4)
model = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
started = time.perf_counter()
beats, downbeats = model(str(source))
elapsed = time.perf_counter() - started
b = np.asarray(beats, float)
d = np.asarray(downbeats, float)
nearest = np.clip(np.searchsorted(b, d), 0, len(b)-1)
counts = np.diff(nearest)
checkpoint = Path.home()/'.cache/torch/hub/checkpoints/beat_this-final0.ckpt'
result = dict(
    schemaVersion='11.2B', recording=str(source.relative_to(ROOT)),
    recordingSha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    checkpointSha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
    model='beat-this==1.1.0 final0', device='cpu', threads=4, dbn=False,
    dependencyVersions={x:version(x) for x in ['beat-this','torch','torchaudio','numpy','soxr','einops','rotary-embedding-torch','soundfile']},
    beats=b.tolist(),downbeats=d.tolist(),beatCount=len(b),downbeatCount=len(d),
    spanBpm=float(60*(len(b)-1)/(b[-1]-b[0])),
    localBpm16BeatSpans=[float(60*16/(b[i+16]-b[i])) for i in range(0,len(b)-16,16)],
    barsByBeatCount=dict(Counter(str(int(x)) for x in counts)),
    gridConsistency={'beatIntervalStdMs':float(np.std(np.diff(b))*1000),
                     'beatIntervalP95DeviationMs':float(np.percentile(abs(np.diff(b)-np.median(np.diff(b))),95)*1000),
                     'fourBeatBarFraction':float(np.mean(counts==4))},
    runtimeSeconds=elapsed,peakRssBytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    uncertainty=['No calibrated confidence score','Musical correctness requires human listening verification'])
output.write_text(json.dumps(result,indent=2)+'\n')
print(source.name,len(b),len(d),round(elapsed,2),result['barsByBeatCount'],flush=True)
