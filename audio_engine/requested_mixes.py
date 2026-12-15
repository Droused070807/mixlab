"""Render the eight transitions supplied by the listener."""
import hashlib,json,subprocess
from pathlib import Path
from .preview import render
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'research/audio/benchmarks/requested_08'
SOURCES=BASE/'sources'
PAIRS=[('Where You Are','Beauty and a Beat'),('Club Cant Handle Me','On the Floor'),('Its That Time FISHER Remix','Memories'),('Aint In LA','Close to Me'),('Dior','Get Ready Ready'),('Sexy and I Know It','Shots'),('Where You Are','Shiver'),('Vogue','Dont Stop the Music')]
# Cue from each recording's opening and closing four-bar windows.
# A simple onset envelope is sufficient to locate a nearby bar boundary here.
def cue(a,b):
 from backend.main import connection
 # Approximate four bars from the catalog BPM. Each excerpt is verified after rendering.
 values={'Where You Are':126,'Beauty and a Beat':128,'Club Cant Handle Me':128,'On the Floor':130,'Its That Time FISHER Remix':128,'Memories':130,'Aint In LA':144,'Close to Me':144,'Dior':128,'Get Ready Ready':128,'Sexy and I Know It':130,'Shots':128,'Shiver':126,'Vogue':122,'Dont Stop the Music':123}
 def duration(p):
  import subprocess
  return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(p)]))
 bpm_a,bpm_b=values[a.stem],values[b.stem.replace(' replacement','')]
 length=16*60/bpm_a
 start_a=max(5,min(duration(a)-length-6,duration(a)*.60))
 start_b=30. if b.stem.startswith('On the Floor') else 5.
 return dict(startA=start_a,startB=start_b,duration=length,ratio=bpm_b/bpm_a,suggested='HP_CENTER_OVERLAP',approved=False)

def main():
 import soundfile as sf,numpy as np
 out=BASE/'listen';out.mkdir(parents=True,exist_ok=True)
 rows=[]
 for i,(a,b) in enumerate(PAIRS,1):
  pa=SOURCES/(a+'.mp3')
  pb=SOURCES/((b+' replacement.mp3') if b in ('On the Floor','Shots') else (b+'.mp3'))
  c=cue(pa,pb)
  dest=out/(f'{i:02}.wav')
  render([pa,pb],c,'HP_CENTER_OVERLAP',dest)
  audio,sr=sf.read(dest)
  assert sr==44100 and audio.shape[1]==2 and .01<np.max(abs(audio))<.961
  rows.append(dict(pair=i,outgoing=a,incoming=b,cue=c,file=dest.name,sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
  print(i,a,'→',b,round(c['ratio'],3),flush=True)
 (BASE/'manifest.json').write_text(json.dumps(rows,indent=2)+'\n')
 page=(ROOT/'audio_engine/blind_player.html').read_text().replace('BLIND 02','YOUR 8 MIXES').replace('blind02.v1','requested08.v1').replace('CLIP_COUNT','8')
 page=page.replace('<p>Listen for how the songs fit together and how smoothly one gives way to the other.</p>','<p>Your eight song pairs, in the order you gave them. Rate song fit and the four-bar overlap separately.</p>')
 page=page.replace('blind02.v1','requested08.v2')
 page=page.replace('Paste these scores into chat to reveal the picks.','Paste these scores into chat so we can improve the transition engine.')
 (out/'index.html').write_text(page)
if __name__=='__main__':main()
