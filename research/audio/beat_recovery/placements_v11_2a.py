"""Inspectable, unrendered placement comparison on two recovered beat grids."""
import json
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
s = json.loads((BASE/'musical_structure_v11_2a.json').read_text())['tracks']
a, b = s['where_you_are'], s['beauty_and_a_beat']
da, db = np.asarray(a['downbeats']), np.asarray(b['downbeats'])
ba, bb = np.asarray(a['beats']), np.asarray(b['beats'])
def boundary(track,t):
    match=min(track['boundaries'],key=lambda x:abs(x['seconds']-t))
    return dict(seconds=match['seconds'],distanceSeconds=abs(match['seconds']-t),type=match['type'],novelty=match['novelty'])
def build(label,bars,exit_time,arrival_time):
    ia=int(np.argmin(abs(da-exit_time))); ib=int(np.argmin(abs(db-arrival_time)))
    sa=ia-bars; sb=ib-bars
    if sa<0 or sb<0: raise ValueError('insufficient bars')
    va=[x['beatCount']==4 for x in a['bars'][sa:ia]]
    vb=[x['beatCount']==4 for x in b['bars'][sb:ib]]
    A0,A1=float(da[sa]),float(da[ia]); B0,B1=float(db[sb]),float(db[ib])
    speed=(B1-B0)/(A1-A0); stretch=1/speed
    out_beats=ba[(ba>=A0-.025)&(ba<A1-.025)]
    in_beats=bb[(bb>=B0-.025)&(bb<B1-.025)]
    if len(out_beats)==len(in_beats):
        errors=(B0+(out_beats-A0)*speed-in_beats)*stretch
        drift=dict(beatCount=len(errors),maxAbsoluteMs=float(max(abs(errors))*1000),medianAbsoluteMs=float(np.median(abs(errors))*1000),endSignedMs=float(errors[-1]*1000))
    else: drift=dict(outgoingBeatCount=len(out_beats),incomingBeatCount=len(in_beats),errorMs=None,reason='unequal beat counts')
    return dict(id=label,status='UNRENDERED_RESEARCH_CANDIDATE',bars=bars,outgoingStart=A0,outgoingEnd=A1,incomingStart=B0,incomingArrival=B1,overlapSeconds=A1-A0,outgoingLocalBpm=60*(len(out_beats)-1)/(out_beats[-1]-out_beats[0]) if len(out_beats)>1 else None,incomingLocalBpm=60*(len(in_beats)-1)/(in_beats[-1]-in_beats[0]) if len(in_beats)>1 else None,incomingPlaybackSpeedRatio=speed,incomingDurationStretchRatio=stretch,predictedAffineBeatError=drift,outgoingBarsFourBeat=va,incomingBarsFourBeat=vb,allIndividualBarsValid=all(va+vb),exitBoundary=boundary(a,A1),entryBoundary=boundary(b,B0),arrivalBoundary=boundary(b,B1),vocalCollisionRisk='UNKNOWN',musicalQuality='UNVERIFIED')
designs=[('P1',4,85.76,60.16),('P2',8,85.76,60.16),('P3',16,85.76,60.16),('P4',8,47.68,45.16)]
rows=[build(*d) for d in designs]
baseline=json.loads((BASE.parents[2]/'research/audio/benchmarks/requested_08/manifest_v4.json').read_text())[0]
rows.insert(0,dict(id='BASELINE',status='PREVIOUS_FAILED_RENDER',outgoingStart=baseline['cue']['startA'],incomingStart=baseline['cue']['startB'],overlapSeconds=baseline['cue']['duration'],incomingPlaybackSpeedRatio=baseline['cue']['ratio'],technique='HP_CENTER_OVERLAP',renderSha256=baseline['sha256'],listenerFeedback='song fit 4/5; transition 1/5; disliked placement',outgoingDownbeatOffsetSeconds=float(min(abs(da-baseline['cue']['startA']))),incomingDownbeatOffsetSeconds=float(min(abs(db-baseline['cue']['startB'])))))
out=dict(schemaVersion='11.2A',pair={'outgoingSha256':a['recordingSha256'],'incomingSha256':b['recordingSha256']},status='PREPARED_NOT_RENDERED',method='Hand-selected combinations of existing phrase_intelligence.py boundaries, exact Beat This! downbeats, four-beat bar validity and affine beat comparison; not a production ranking',techniqueForFutureComparison='HP_CENTER_OVERLAP',vocalActivity='UNKNOWN',candidates=rows,blindExperiment={'renderGate':'Beauty and a Beat human beat/downbeat listening validation must pass first','files':[{'blindId':f'T{i:02d}','candidateId':x['id']} for i,x in enumerate(rows,1)],'filenameMappingVisibility':'Keep key separate from blinded clips; randomize presentation before rendering','commonGainPolicy':'Apply one identical integrated-loudness target and true-peak ceiling to all rendered transitions; do not normalize per excerpt by ear','evaluationFields':['songFit_1to5','transitionQuality_1to5','beatAlignment_1to5','phraseArrival_1to5','vocalCollision_yes_no_unknown','preferredPlacement','failureReason','listenerNotes']})
(BASE/'placements_v11_2a.json').write_text(json.dumps(out,indent=2)+'\n')
for x in rows: print(x['id'],x.get('outgoingStart'),x.get('incomingStart'),x.get('bars'),x.get('allIndividualBarsValid'),x.get('predictedAffineBeatError'))
