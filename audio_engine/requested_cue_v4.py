"""Beat aligned cue study for the user's eight pairs."""
import hashlib,json
from pathlib import Path
import numpy as np,soundfile as sf
from .preview import render
from .requested_mixes import BASE,SOURCES,PAIRS,cue as old_cue
from .requested_cue_v3 import envelope,section_candidates
from .requested_beat_grid import grid

BPMS={'Where You Are':126,'Beauty and a Beat':128,'Club Cant Handle Me':128,'On the Floor':130,'Its That Time FISHER Remix':128,'Memories':130,'Aint In LA':144,'Close to Me':144,'Dior':128,'Get Ready Ready':128,'Sexy and I Know It':130,'Shots':128,'Shiver':126,'Vogue':122,'Dont Stop the Music':123}
def main():
 out=BASE/'listen_v4';out.mkdir(exist_ok=True)
 rows=[]
 for i,(a,b) in enumerate(PAIRS,1):
  pa=SOURCES/(a+'.mp3');pb=SOURCES/((b+' replacement.mp3') if b in ('On the Floor','Shots') else (b+'.mp3'))
  base=old_cue(pa,pb);length=base['duration'];ratio=base['ratio']
  ga,ea=grid(pa,BPMS[a]);gb,eb=grid(pb,BPMS[b])
  aa=section_candidates(ea,length,'out');bb=section_candidates(eb,length/ratio,'in')
  # Snap both decks to the same beat number within a bar.
  def choose(candidates,beats):
   best=[]
   for strength,t,*_ in candidates:
    k=np.argmin(abs(beats-t));snapped=float(beats[k]);error=abs(snapped-t)
    if error<.30 and snapped>5:
     best.append((strength-.2*error,snapped,int(k)))
   if not best:raise ValueError('No beat aligned phrase candidate')
   return max(best)
  ca=choose(aa,ga);cb=choose(bb,gb)
  selected={**base,'startA':ca[1],'startB':cb[1]}
  dest=out/f'{i:02}.wav';render([pa,pb],selected,'HP_CENTER_OVERLAP',dest)
  y,sr=sf.read(dest)
  assert sr==44100 and y.shape[1]==2 and np.isfinite(y).all() and .01<abs(y).max()<.961
  rows.append(dict(pair=i,outgoing=a,incoming=b,cue=selected,outgoingBeat=ca[2],incomingBeat=cb[2],file=dest.name,sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
  print(i,round(ca[1],2),round(cb[1],2),flush=True)
 (BASE/'manifest_v4.json').write_text(json.dumps(rows,indent=2)+'\n')
 page=(BASE/'listen/index.html').read_text().replace('requested08.v2','requested08.v4').replace('Your eight song pairs, in the order you gave them. Rate song fit and the four-bar overlap separately.','Beat-aligned cue study for your eight pairs. Rate song fit and transition separately.')
 (out/'index.html').write_text(page)
if __name__=='__main__':main()
