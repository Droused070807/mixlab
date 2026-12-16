"""Render the exploratory held-out fallback with unchanged HP_CENTER_OVERLAP DSP."""
import hashlib
import json
import random
import re
import subprocess
from pathlib import Path

from audio_engine.preview import render

ROOT = Path(__file__).resolve().parents[3]
BASE = Path(__file__).resolve().parent
OUT = BASE / 'heldout_fallback_comparison_v11_2b3'
OUT.mkdir(exist_ok=True)
plan = json.loads((BASE/'heldout_fallback_candidates_v11_2b3.json').read_text())
judgment = json.loads((BASE/'heldout_pair_human_validation_v11_2b2.json').read_text())
assert len(judgment['judgments'])==10
assert all(x['beatMarkers']=='PASS' and x['downbeatMarkers']=='PASS' for x in judgment['judgments'])
a = ROOT/'research/audio/benchmarks/requested_08/sources/Club Cant Handle Me.mp3'
b = ROOT/'research/audio/benchmarks/requested_08/sources/On the Floor.mp3'
ids = ['H01','H02','H03','H04','H05']
candidates = list(plan['candidates'])
random.SystemRandom().shuffle(candidates)
key = []
public = []
for blind, candidate in zip(ids,candidates):
    cid = candidate['id']
    if cid=='BASELINE':
        cue = dict(startA=candidate['outgoingStart'],startB=candidate['incomingStart'],duration=candidate['overlapSeconds'],ratio=candidate['incomingDurationStretchRatio'])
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
    # Keep the actual rendered clips tightly matched despite loudnorm's rounding.
    offset_db = -16-float(result['output_i'])
    if abs(offset_db)>.05:
        corrected = OUT/(blind+'-corrected.wav')
        subprocess.run(['ffmpeg','-hide_banner','-y','-nostdin','-i',str(final),'-af',f'volume={offset_db:.4f}dB','-ar','44100','-ac','2','-c:a','pcm_s16le',str(corrected)],capture_output=True,text=True,check=True)
        corrected.replace(final)
        result['output_i']=f'{float(result["output_i"])+offset_db:.2f}'
        result['output_tp']=f'{float(result["output_tp"])+offset_db:.2f}'
    def measure(path):
        check=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(path),'-af','loudnorm=I=-16:TP=-1:LRA=11:print_format=json','-f','null','-'],capture_output=True,text=True,check=True)
        return json.loads(re.search(r'\{\s*"input_i".*?\}',check.stderr,re.S).group())
    actual=measure(final)
    correction=-16-float(actual['input_i'])
    if abs(correction)>.05:
        corrected=OUT/(blind+'-corrected.wav')
        subprocess.run(['ffmpeg','-hide_banner','-y','-nostdin','-i',str(final),'-af',f'volume={correction:.4f}dB','-ar','44100','-ac','2','-c:a','pcm_s16le',str(corrected)],capture_output=True,text=True,check=True)
        corrected.replace(final)
        actual=measure(final)
    raw.unlink()
    key.append(dict(blindId=blind,candidateId=cid,cue=cue))
    public.append(dict(blindId=blind,file=final.name,sha256=hashlib.sha256(final.read_bytes()).hexdigest(),technique='HP_CENTER_OVERLAP',targetIntegratedLufs=-16,targetTruePeakDbtp=-1,measuredOutputLufs=actual['input_i'],measuredOutputTruePeakDbtp=actual['input_tp']))
    print(blind,'rendered',flush=True)
(OUT/'blind_key.json').write_text(json.dumps(dict(schemaVersion='11.2B.3',status='KEEP_HIDDEN_UNTIL_RATINGS_COMPLETE',mapping=key),indent=2)+'\n')
(OUT/'public_manifest.json').write_text(json.dumps(dict(schemaVersion='11.2B.3',status='EXPLORATORY_HUMAN_LISTENING_REQUIRED',outgoingRecordingSha256=plan['pair']['outgoingRecordingSha256'],incomingRecordingSha256=plan['pair']['incomingRecordingSha256'],humanValidationSha256=hashlib.sha256((BASE/'heldout_pair_human_validation_v11_2b2.json').read_bytes()).hexdigest(),fallbackProtocolSha256=plan['fallbackProtocolSha256'],commonGainPolicy='FFmpeg loudnorm two-pass linear, target -16 LUFS and -1 dBTP; all clips use same HP_CENTER_OVERLAP engine',interpretationLimit='Fallback selected after structure inspection; cannot validate frozen primary rule',clips=public),indent=2)+'\n')
(OUT/'ratings_template.json').write_text(json.dumps(dict(schemaVersion='11.2B.3',instructions='Rate before opening blind_key.json. Song fit and transition quality are separate.',ratings=[dict(blindId=x['blindId'],songFit_1to5=None,transitionQuality_1to5=None,beatAlignment_1to5=None,phraseArrival_1to5=None,vocalCollision='UNKNOWN',failureReason=None,notes=None) for x in public]),indent=2)+'\n')
page=['<!doctype html><meta charset="utf-8"><title>MixLab held-out placement comparison</title><style>body{font:16px system-ui;background:#111;color:#eee;max-width:780px;margin:40px auto}audio{width:100%}</style><h1>Club Can’t Handle Me → On the Floor</h1><p>Exploratory placement comparison with the previous failed baseline. Every clip uses HP_CENTER_OVERLAP and the same loudness target. Rate song fit and transition quality separately. The candidate key is concealed.</p>']
for row in public: page.append(f'<h2>{row["blindId"]}</h2><audio controls src="{row["file"]}"></audio>')
(OUT/'index.html').write_text('\n'.join(page))
