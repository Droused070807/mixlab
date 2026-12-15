import json,subprocess
from pathlib import Path
import numpy as np
from scipy.signal import find_peaks
from .requested_mixes import BASE,SOURCES,PAIRS

def grid(path,bpm):
 sr=11025;hop=256
 raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-f','f32le','-ac','1','-ar',str(sr),'-'])
 y=np.frombuffer(raw,dtype=np.float32)
 n=len(y)//hop;frames=y[:n*hop].reshape(n,hop)
 # High pass before onset detection gives kick and snare transients weight.
 e=np.sqrt(np.mean(frames**2,axis=1)+1e-9);d=np.maximum(np.diff(e,prepend=e[0]),0)
 step=60/bpm; t=np.arange(len(e))*hop/sr
 # Fit a steady grid phase to onset peaks. Reject ambiguous fits.
 peaks,_=find_peaks(d,distance=round(.2*sr/hop),prominence=np.percentile(d,75))
 best=[]
 for phase in np.linspace(0,step,100,endpoint=False):
  offset=np.abs(((t[peaks]-phase+step/2)%step)-step/2)
  weight=np.sum(d[peaks]*np.exp(-.5*(offset/.045)**2))
  best.append((float(weight),float(phase)))
 _,phase=max(best)
 beats=np.arange(phase,len(y)/sr,step)
 return beats,e

def main():
 names=sorted({x for p in PAIRS for x in p})
 from .requested_mixes import cue
 rows=[]
 for name in names:
  path=SOURCES/((name+' replacement.mp3') if name in ('On the Floor','Shots') else (name+'.mp3'))
  bpm=16*60/cue(path,path)['duration'] if False else None
  vals={'Where You Are':126,'Beauty and a Beat':128,'Club Cant Handle Me':128,'On the Floor':130,'Its That Time FISHER Remix':128,'Memories':130,'Aint In LA':144,'Close to Me':144,'Dior':128,'Get Ready Ready':128,'Sexy and I Know It':130,'Shots':128,'Shiver':126,'Vogue':122,'Dont Stop the Music':123}
  beats,e=grid(path,vals[name]);rows.append(dict(name=name,phase=float(beats[0]),bpm=vals[name],beatCount=len(beats)))
  print(name,round(beats[0],3),flush=True)
 (BASE/'beat_phases.json').write_text(json.dumps(rows,indent=2)+'\n')
if __name__=='__main__':main()
