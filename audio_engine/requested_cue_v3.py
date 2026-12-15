"""Section-aware cue alternatives for the eight listener-supplied pairs."""
import json,hashlib,subprocess
from pathlib import Path
import numpy as np,soundfile as sf
from scipy.signal import find_peaks
from .preview import render
from .requested_mixes import BASE,SOURCES,PAIRS,cue as old_cue

SR=11025;HOP=256

def envelope(path):
 raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-f','f32le','-ac','1','-ar',str(SR),'-'])
 y=np.frombuffer(raw,dtype=np.float32)
 n=len(y)//HOP
 return np.sqrt(np.mean(y[:n*HOP].reshape(n,HOP)**2,axis=1)+1e-9)

def section_candidates(rms,bars,role):
 beat=bars/16
 phrase=bars*2
 length=len(rms)*HOP/SR
 # Evaluate phrase boundaries on a quarter-bar grid. Prefer an outgoing
 # energy release and an incoming lift near a clear transient.
 raw=[]
 for t in np.arange(12,min(length-bars-8,190),beat*4):
  j=round(t*SR/HOP);n=round(bars*SR/HOP)
  if j-n<0 or j+n>=len(rms):continue
  before=float(np.mean(rms[j-n:j]));after=float(np.mean(rms[j:j+n]))
  transient=float(max(0,rms[j:j+8].max()-before))
  if role=='out':
   val=before-after+.15*transient
   if before<.08:continue
  else:
   val=after-before+.20*transient
   if after<.08:continue
  raw.append((val,float(t),before,after))
 return sorted(raw,reverse=True)[:10]

def main():
 out=BASE/'listen_v3';out.mkdir(exist_ok=True)
 rows=[]
 for i,(a,b) in enumerate(PAIRS,1):
  pa=SOURCES/(a+'.mp3');pb=SOURCES/((b+' replacement.mp3') if b in ('On the Floor','Shots') else (b+'.mp3'))
  base=old_cue(pa,pb);bars=base['duration'];ratio=base['ratio']
  ra,rb=envelope(pa),envelope(pb)
  aa=section_candidates(ra,bars,'out');bb=section_candidates(rb,bars/ratio,'in')
  if not aa or not bb:raise ValueError('No cue candidates '+a+' '+b)
  # Both cues are selected at changes in energy. This is a hypothesis for listening,
  # because these recordings lack validated phrase annotations.
  ca,cb=aa[0],bb[0]
  chosen={**base,'startA':ca[1],'startB':cb[1]}
  dest=out/f'{i:02}.wav';render([pa,pb],chosen,'HP_CENTER_OVERLAP',dest)
  y,sr=sf.read(dest)
  assert sr==44100 and y.shape[1]==2 and np.isfinite(y).all() and .01<abs(y).max()<.961
  rows.append(dict(pair=i,outgoing=a,incoming=b,cue=chosen,outgoingChange=ca[0],incomingChange=cb[0],file=dest.name,sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
  print(i,round(ca[1],2),round(cb[1],2),flush=True)
 (BASE/'manifest_v3.json').write_text(json.dumps(rows,indent=2)+'\n')
 page=(BASE/'listen/index.html').read_text().replace('requested08.v2','requested08.v3').replace('Your eight song pairs, in the order you gave them. Rate song fit and the four-bar overlap separately.','New section-based cue positions for your eight pairs. Rate song fit and transition separately.')
 (out/'index.html').write_text(page)
if __name__=='__main__':main()
