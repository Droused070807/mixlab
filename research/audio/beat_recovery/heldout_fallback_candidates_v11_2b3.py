"""Research-only application of existing structure weights to validated held-out grids."""
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[2]
if len(sys.argv)==1:
    protocol=BASE/'heldout_fallback_protocol_v11_2b3.json'
    structure=json.loads((BASE/'musical_structure_v11_2b.json').read_text())['tracks']
    outgoing_key,incoming_key,manifest_index,output_name='club_cant_handle_me','on_the_floor',1,'heldout_fallback_candidates_v11_2b3.json'
else:
    outgoing_key,incoming_key,structure_name,manifest_index,output_name,protocol_name=sys.argv[1:7]
    manifest_index=int(manifest_index)
    protocol=BASE/protocol_name
    structure=json.loads((BASE/structure_name).read_text())['tracks']
outgoing=structure[outgoing_key];incoming=structure[incoming_key]
ba=np.asarray(outgoing['beats']);bb=np.asarray(incoming['beats'])
da=np.asarray(outgoing['downbeats']);db=np.asarray(incoming['downbeats'])

def boundary_score(track,seconds,role):
    best=0.;chosen=None
    for boundary in track['boundaries']:
        if not boundary['localFourBeatGrid']:continue
        distance=abs(boundary['seconds']-seconds)
        if distance>4:continue
        proximity=math.exp(-.5*(distance/1.5)**2)
        strength=min(1.,boundary['novelty']/2)
        weights={'EXIT':{'ENERGY_FALL':1.,'TEXTURE_CHANGE':.6,'ENERGY_RISE':.4},'ENTRY':{'ENERGY_RISE':1.,'TEXTURE_CHANGE':.6,'ENERGY_FALL':.4}}
        score=proximity*strength*weights[role][boundary['type']]
        if score>best:best=score;chosen=boundary
    return best,chosen

def candidate(exit_boundary,arrival_boundary,bars):
    ia=exit_boundary['barIndex'];ib=arrival_boundary['barIndex']
    sa=ia-bars;sb=ib-bars
    if sa<0 or sb<0:return None
    outbars=outgoing['bars'][sa:ia];inbars=incoming['bars'][sb:ib]
    if len(outbars)!=bars or len(inbars)!=bars:return None
    if any(x['beatCount']!=4 for x in outbars+inbars):return None
    if any(y['index']!=x['index']+1 for x,y in zip(outbars,outbars[1:])):return None
    if any(y['index']!=x['index']+1 for x,y in zip(inbars,inbars[1:])):return None
    A0,A1=float(da[sa]),float(da[ia]);B0,B1=float(db[sb]),float(db[ib])
    if abs(outbars[0]['start']-A0)>.1 or abs(inbars[0]['start']-B0)>.1:return None
    ratio=(A1-A0)/(B1-B0)
    if not .92<=ratio<=1.08:return None
    outbeats=ba[(ba>=A0-.025)&(ba<A1-.025)];inbeats=bb[(bb>=B0-.025)&(bb<B1-.025)]
    if len(outbeats)!=len(inbeats) or len(outbeats)!=4*bars:return None
    speed=1/ratio
    errors=(B0+(outbeats-A0)*speed-inbeats)*ratio
    ex,eb=boundary_score(outgoing,A1,'EXIT')
    en,nb=boundary_score(incoming,B0,'ENTRY')
    ar,ab=boundary_score(incoming,B1,'ENTRY')
    structure_score=.45*ex+.20*en+.35*ar
    return dict(status='EXPLORATORY_UNRENDERED',bars=bars,outgoingStart=A0,outgoingEnd=A1,incomingStart=B0,incomingArrival=B1,overlapSeconds=A1-A0,incomingDurationStretchRatio=ratio,outgoingLocalBpm=float(60*(len(outbeats)-1)/(outbeats[-1]-outbeats[0])),incomingLocalBpm=float(60*(len(inbeats)-1)/(inbeats[-1]-inbeats[0])),predictedAffineBeatError=dict(maxAbsoluteMs=float(np.max(abs(errors))*1000),medianAbsoluteMs=float(np.median(abs(errors))*1000)),allIndividualBarsValid=True,exitBoundary=dict(seconds=A1,type=exit_boundary['type'],novelty=exit_boundary['novelty']),entryBoundary=None if nb is None else dict(seconds=nb['seconds'],type=nb['type']),arrivalBoundary=dict(seconds=B1,type=arrival_boundary['type'],novelty=arrival_boundary['novelty']),structureScore=100*structure_score,vocalCollisionRisk='UNKNOWN')

exits=[x for x in outgoing['boundaries'] if x['type']=='TEXTURE_CHANGE' and x['localFourBeatGrid']]
arrivals=[x for x in incoming['boundaries'] if x['type']=='ENERGY_RISE' and x['localFourBeatGrid']]
options=[]
for ex in exits:
    for ar in arrivals:
        c=candidate(ex,ar,4)
        if c:options.append((c,ex,ar))
options.sort(key=lambda x:(-x[0]['structureScore'],x[0]['predictedAffineBeatError']['maxAbsoluteMs'],x[0]['outgoingStart'],x[0]['incomingStart']))
assert options,'No valid texture-change fallback'
selected=[]
for bars in [4,8,16]:
    c=candidate(options[0][1],options[0][2],bars)
    if c:c['id']=f'F{bars}';selected.append(c)
for _,ex,ar in options[1:]:
    if ex['barIndex']==options[0][1]['barIndex'] and ar['barIndex']==options[0][2]['barIndex']:continue
    c=candidate(ex,ar,4)
    if c:c['id']='ALT4';selected.append(c);break
baseline=json.loads((ROOT/'research/audio/benchmarks/requested_08/manifest_v4.json').read_text())[manifest_index]
selected.insert(0,dict(id='BASELINE',status='PREVIOUS_FAILED_CUE',outgoingStart=baseline['cue']['startA'],incomingStart=baseline['cue']['startB'],overlapSeconds=baseline['cue']['duration'],incomingDurationStretchRatio=baseline['cue']['ratio'],technique='HP_CENTER_OVERLAP',previousRenderSha256=baseline['sha256'],outgoingDownbeatOffsetSeconds=float(min(abs(da-baseline['cue']['startA']))),incomingDownbeatOffsetSeconds=float(min(abs(db-baseline['cue']['startB'])))))
result=dict(schemaVersion='11.2B.3' if len(sys.argv)==1 else '11.2C',status='PREPARED_NOT_RENDERED',fallbackProtocolSha256=hashlib.sha256(protocol.read_bytes()).hexdigest(),pair=dict(outgoingRecordingSha256=outgoing['recordingSha256'],incomingRecordingSha256=incoming['recordingSha256']),eligibleFourBarBoundaryPairs=len(options),candidates=selected,interpretationLimit='No listening result yet; report eligibility denominator and human gate separately')
if len(sys.argv)==1:
    result['humanValidationSha256']=hashlib.sha256((BASE/'heldout_pair_human_validation_v11_2b2.json').read_bytes()).hexdigest()
(BASE/output_name).write_text(json.dumps(result,indent=2)+'\n')
for x in selected:print(x['id'],x['outgoingStart'],x['incomingStart'],x.get('bars'),x.get('structureScore'),x.get('predictedAffineBeatError'))
