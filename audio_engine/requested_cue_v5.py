"""Bounded beat and phrase analysis for eight requested transitions."""
import json,hashlib,subprocess
from pathlib import Path
import numpy as np,soundfile as sf
from scipy.signal import find_peaks
from .preview import render
from .requested_mixes import BASE,SOURCES,PAIRS,cue as prior
SR=11025;HOP=256
BPMS={'Where You Are':126,'Beauty and a Beat':128,'Club Cant Handle Me':128,'On the Floor':130,'Its That Time FISHER Remix':128,'Memories':130,'Aint In LA':144,'Close to Me':144,'Dior':128,'Get Ready Ready':128,'Sexy and I Know It':130,'Shots':128,'Shiver':126,'Vogue':122,'Dont Stop the Music':123}

def metrics(path,bpm):
 raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-f','f32le','-ac','1','-ar',str(SR),'-'])
 y=np.frombuffer(raw,np.float32);n=len(y)//HOP
 block=y[:n*HOP].reshape(n,HOP)
 rms=np.sqrt(np.mean(block**2,axis=1)+1e-8)
 # Spectral flux emphasizes attacks while RMS reveals section changes.
 from scipy.signal import stft
 _,_,z=stft(y,SR,nperseg=1024,noverlap=768)
 mag=abs(z);flux=np.maximum(np.diff(mag,axis=1,prepend=mag[:,:1]),0).mean(axis=0)
 flux=flux[:n];flux/=max(np.percentile(flux,99),1e-8)
 t=np.arange(n)*HOP/SR;beat=60/bpm;bar=4*beat
 best=[]
 for phase in np.arange(0,beat,0.005):
  pos=np.arange(phase,t[-1],beat)
  idx=np.clip(np.rint(pos*SR/HOP).astype(int),0,n-1)
  score=float(np.mean(flux[idx]))
  best.append((score,phase))
 phase=max(best)[1]
 return dict(rms=rms,flux=flux,phase=float(phase),beat=beat,bar=bar,duration=len(y)/SR)

def candidates(m,role):
 r=m['rms'];f=m['flux'];beat=m['beat'];bar=m['bar'];phase=m['phase'];duration=m['duration'];n=len(r)
 choices=[]
 for parity in range(4):
  # Bar phase is uncertain by up to three beats. Evaluate all four.
  offset=phase+parity*beat
  for k in range(4,int((duration-16)/bar)):
   t=offset+k*bar;j=int(t*SR/HOP);w=int(4*bar*SR/HOP)
   if j-w<0 or j+w>=n:continue
   before=float(np.mean(r[j-w:j]));after=float(np.mean(r[j:j+w]))
   attack=float(np.max(f[j:j+12]));balance=min(before,after)/max(before,after,.001)
   if role=='out':
    if before<.07:continue
    score=.5*(before-after)+.25*attack+.25*balance
   else:
    if after<.07:continue
    score=.5*(after-before)+.25*attack+.25*balance
   choices.append(dict(time=float(t),phase=parity,score=score,before=before,after=after))
 return sorted(choices,key=lambda x:-x['score'])[:30]

def choose_pair(a,b,prior_a,prior_b):
 possible=[]
 for x in a:
  for y in b:
   # Keep two nearby phrase choices rather than always taking the largest novelty.
   if x['phase']!=y['phase']:continue
   if abs(x['time']-prior_a)<4 and abs(y['time']-prior_b)<4:continue
   score=x['score']+y['score']
   score-=.0005*(x['time']+y['time'])
   possible.append((score,x,y))
 if not possible:raise ValueError('No alternatives')
 return max(possible,key=lambda z:z[0])[1:]

def main():
 out=BASE/'listen_v5';out.mkdir(exist_ok=True)
 metrics_cache={};rows=[]
 old=json.loads((BASE/'manifest.json').read_text())
 for i,(a,b) in enumerate(PAIRS,1):
  pa=SOURCES/(a+'.mp3');pb=SOURCES/((b+' replacement.mp3') if b in ('On the Floor','Shots') else (b+'.mp3'))
  for name,p in ((a,pa),(b,pb)):
   if name not in metrics_cache:metrics_cache[name]=metrics(p,BPMS[name])
  ma,mb=metrics_cache[a],metrics_cache[b]
  ca,cb=choose_pair(candidates(ma,'out'),candidates(mb,'in'),old[i-1]['cue']['startA'],old[i-1]['cue']['startB'])
  c=prior(pa,pb);c.update(startA=ca['time'],startB=cb['time'])
  dest=out/f'{i:02}.wav';render([pa,pb],c,'HP_CENTER_OVERLAP',dest)
  y,sr=sf.read(dest);assert sr==44100 and y.shape[1]==2 and np.isfinite(y).all() and .01<abs(y).max()<.961
  rows.append(dict(pair=i,outgoing=a,incoming=b,cue=c,cueEvidence={'outgoing':ca,'incoming':cb},file=dest.name,sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
  print(i,round(ca['time'],2),round(cb['time'],2),ca['phase'],cb['phase'],flush=True)
 (BASE/'manifest_v5.json').write_text(json.dumps(rows,indent=2)+'\n')
 page=(BASE/'listen/index.html').read_text().replace('requested08.v2','requested08.v5').replace('Your eight song pairs, in the order you gave them. Rate song fit and the four-bar overlap separately.','New bar and section candidates for your eight pairs. Rate song fit and transition separately.')
 (out/'index.html').write_text(page)
if __name__=='__main__':main()
