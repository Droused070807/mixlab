"""Render the gated five-way research comparison; no production imports are modified."""
import hashlib
import json
import random
import re
import subprocess
from pathlib import Path

from audio_engine.preview import render

ROOT = Path(__file__).resolve().parents[3]
BASE = Path(__file__).resolve().parent
OUT = BASE / 'placement_comparison_v11_2a1'
OUT.mkdir(exist_ok=True)
plan = json.loads((BASE/'placements_v11_2a.json').read_text())
judgment = json.loads((BASE/'beauty_and_a_beat_human_validation_v11_2a1.json').read_text())
assert all(x['beats']=='PASS' and x['downbeats']=='PASS' for x in judgment['judgments'])
a = ROOT/'research/audio/benchmarks/requested_08/sources/Where You Are.mp3'
b = ROOT/'research/audio/benchmarks/requested_08/sources/Beauty and a Beat.mp3'
ids = ['C01','C02','C03','C04','C05']
candidates = list(plan['candidates'])
random.SystemRandom().shuffle(candidates)
key = []
public = []
for blind, candidate in zip(ids,candidates):
    cid = candidate['id']
    if cid=='BASELINE':
        cue = dict(startA=candidate['outgoingStart'],startB=candidate['incomingStart'],duration=candidate['overlapSeconds'],ratio=candidate['incomingPlaybackSpeedRatio'])
    else:
        cue = dict(startA=candidate['outgoingStart'],startB=candidate['incomingStart'],duration=candidate['overlapSeconds'],ratio=candidate['incomingDurationStretchRatio'])
    raw = OUT/(blind+'-raw.wav')
    final = OUT/(blind+'.wav')
    render([str(a),str(b)],cue,'HP_CENTER_OVERLAP',str(raw))
    first = subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(raw),'-af','loudnorm=I=-16:TP=-1:LRA=11:print_format=json','-f','null','-'],capture_output=True,text=True,check=True)
    match = re.search(r'\{\s*"input_i".*?\}',first.stderr,re.S)
    if not match: raise RuntimeError('loudnorm measurements missing')
    measured = json.loads(match.group())
    args = ':'.join(f'{name}={measured[field]}' for name,field in [('measured_I','input_i'),('measured_TP','input_tp'),('measured_LRA','input_lra'),('measured_thresh','input_thresh')])
    filt=f'loudnorm=I=-16:TP=-1:LRA=11:{args}:offset={measured["target_offset"]}:linear=true:print_format=json'
    second = subprocess.run(['ffmpeg','-hide_banner','-y','-nostdin','-i',str(raw),'-af',filt,'-ar','44100','-ac','2','-c:a','pcm_s16le',str(final)],capture_output=True,text=True,check=True)
    second_match = re.search(r'\{\s*"input_i".*?\}',second.stderr,re.S)
    result = json.loads(second_match.group()) if second_match else {}
    raw.unlink()
    key.append(dict(blindId=blind,candidateId=cid,cue=cue))
    public.append(dict(blindId=blind,file=final.name,sha256=hashlib.sha256(final.read_bytes()).hexdigest(),technique='HP_CENTER_OVERLAP',targetIntegratedLufs=-16,targetTruePeakDbtp=-1,measuredOutputLufs=result.get('output_i'),measuredOutputTruePeakDbtp=result.get('output_tp')))
    print(blind,'rendered',flush=True)
(OUT/'blind_key.json').write_text(json.dumps(dict(schemaVersion='11.2A.1',status='KEEP_HIDDEN_UNTIL_RATINGS_COMPLETE',mapping=key),indent=2)+'\n')
(OUT/'public_manifest.json').write_text(json.dumps(dict(schemaVersion='11.2A.1',status='HUMAN_LISTENING_REQUIRED',outgoingRecordingSha256=plan['pair']['outgoingSha256'],incomingRecordingSha256=plan['pair']['incomingSha256'],beautyValidationSha256=hashlib.sha256((BASE/'beauty_and_a_beat_human_validation_v11_2a1.json').read_bytes()).hexdigest(),commonGainPolicy='FFmpeg loudnorm two-pass linear, target -16 LUFS and -1 dBTP; all clips use same HP_CENTER_OVERLAP engine',clips=public),indent=2)+'\n')
(OUT/'ratings_template.json').write_text(json.dumps(dict(schemaVersion='11.2A.1',instructions='Rate before opening blind_key.json. Song fit and transition quality are separate.',ratings=[dict(blindId=x['blindId'],songFit_1to5=None,transitionQuality_1to5=None,beatAlignment_1to5=None,phraseArrival_1to5=None,vocalCollision='UNKNOWN',failureReason=None,notes=None) for x in public]),indent=2)+'\n')
page=['<!doctype html><meta charset="utf-8"><title>MixLab placement comparison</title><style>body{font:16px system-ui;background:#111;color:#eee;max-width:780px;margin:40px auto}audio{width:100%}</style><h1>Where You Are → Beauty and a Beat</h1><p>Five placement candidates, including the previous failed baseline. All use HP_CENTER_OVERLAP and the same loudness target. Rate song fit and transition quality separately. The candidate key is concealed.</p>']
for row in public: page.append(f'<h2>{row["blindId"]}</h2><audio controls src="{row["file"]}"></audio>')
(OUT/'index.html').write_text('\n'.join(page))
