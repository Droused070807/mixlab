import {test} from 'node:test';
import assert from 'node:assert/strict';
import {recordingRequest,mergeMetadata,audioStatusLabel,applyAudioResolution} from './recordingIdentity.js';

test('preserves full recording credits and never silently promotes a candidate',()=>{
  const t={spotifyId:'abc',name:'Tune (Remix) — One, Two',duration:181,isrc:'USABC2600001',
    audioResolution:{status:'candidate',candidateAudioIds:['a'.repeat(64)]}};
  assert.deepEqual(recordingRequest(t),{spotifyId:'abc',catalogId:null,audioId:null,
    isrc:t.isrc,title:'Tune (Remix)',artists:'One, Two',duration:181});
});

test('preserves manual fields and annotates enriched metadata',()=>{
  const track={spotifyId:'abc',name:'Tune — One',bpm:120,key:'',energy:.4,source:'Manual'};
  const match={spotifyId:'other',catalogId:'other',bpm:130,key:'8A',energy:.7,danceability:.8,
    source:'Local catalog',catalogMatch:'metadata_candidate'};
  const result=mergeMetadata(track,match);
  assert.equal(result.bpm,120);
  assert.equal(result.energy,.4);
  assert.equal(result.key,'8A');
  assert.equal(result.danceability,.8);
  assert.equal(result.catalogId,'other');
  assert.equal(result.catalogMatch,'metadata_candidate');
  assert.deepEqual(result.metadataProvenance,{key:'Local catalog',danceability:'Local catalog'});
});
test('missing audio is explicitly metadata-only',()=>{
  assert.equal(audioStatusLabel({status:'unavailable'}),'Metadata only · no local audio');
  assert.equal(audioStatusLabel({status:'candidate'}),'Local version · review');
});

test('linked audio fills missing BPM but never uses candidate metadata or overwrites manual data',()=>{
  const t={name:'Tune — One',bpm:0,key:''};
  const meta={bpm:119.95,key:null,bpmSource:'Local audio · estimated beat-grid BPM'};
  assert.equal(applyAudioResolution(t,{status:'candidate',metadata:meta}).bpm,0);
  assert.equal(applyAudioResolution(t,{status:'linked',metadata:meta}).bpm,120);
  assert.equal(applyAudioResolution({...t,bpm:128},{status:'linked',metadata:meta}).bpm,128);
  assert.equal(applyAudioResolution(t,{status:'linked',metadata:meta}).key,'');
});
