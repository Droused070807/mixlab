import json,hashlib,time
from pathlib import Path
import numpy as np
from beat_this.inference import File2Beats
BASE=Path('research/audio/benchmarks/requested_08')
files=sorted((BASE/'sources').glob('*.mp3'))
model=File2Beats(checkpoint_path='final0',device='cpu',dbn=False)
result={}
for p in files:
 start=time.perf_counter()
 beats,downbeats=model(str(p))
 beats=np.asarray(beats,float);downbeats=np.asarray(downbeats,float)
 result[p.stem]=dict(beats=beats.tolist(),downbeats=downbeats.tolist(),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
 print(p.stem,len(beats),len(downbeats),round(time.perf_counter()-start,1),flush=True)
 (BASE/'real_beats.json').write_text(json.dumps(result))
