import test from 'node:test';
import assert from 'node:assert/strict';
import {restoreSet,withEntryIds,pairKey,pairsFor,retainPlans,generateMissing,pairFingerprint,currentValidation} from './transitionQueue.js';

const track=(name)=>({name,bpm:120,key:'8A'});
test('migration preserves directional settings and unique duplicate occurrences',()=>{
  const {tracks,plans}=restoreSet({tracks:[track('A'),track('B'),track('A')],plans:{0:{out:'00:10'},1:{out:'00:20'}}});
  assert.equal(new Set(tracks.map(t=>t.entryId)).size,3);
  assert.equal(plans[pairKey(tracks[0],tracks[1])].out,'00:10');
  assert.equal(plans[pairKey(tracks[1],tracks[2])].out,'00:20');
  assert.deepEqual(restoreSet({tracks,plans}),{tracks,plans});
});
test('reorder and deletion retain only identical directional adjacencies',()=>{
  const [a,b,c,d]=withEntryIds(['A','B','C','D'].map(track));
  const plans=generateMissing([a,b,c,d],'Seamless',{[pairKey(a,b)]:{out:'manual'}});
  const next=retainPlans([c,d,a,b],plans);
  assert.equal(next[pairKey(a,b)].out,'manual');
  assert.ok(next[pairKey(c,d)]);
  assert.equal(Object.keys(next).length,2);
  assert.deepEqual(retainPlans([b,a],plans),{});
  assert.equal(generateMissing([c,d,a,b],'Festival',next)[pairKey(a,b)].out,'manual');
});
test('validation results cannot cross direction, occurrence or identity edits',()=>{
  const [a,b]=withEntryIds([track('A'),track('B')]);
  const [p]=pairsFor([a,b]);
  const result={status:'plan_available'};
  const rows={[p.pairId]:{fingerprint:pairFingerprint(p),result}};
  assert.equal(currentValidation(p,rows),result);
  assert.equal(currentValidation(pairsFor([b,a])[0],rows),null);
  assert.equal(currentValidation(pairsFor([{...a,isrc:'NEW'},b])[0],rows),null);
  assert.equal(currentValidation(undefined,rows),null);
  assert.notEqual(withEntryIds([a],[a])[0].entryId,a.entryId);
});
