import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {playlistMatches} from './playlistMix.js';
import {suggestions} from './myMusic.js';
import {recommendPlaylist} from './localCatalog.js';
import {transitionLabel} from './recommendationLabels.js';
const fixture=JSON.parse(readFileSync(new URL('../../tests/fixtures/playlist_rank.json',import.meta.url),'utf8'));

test('browser scoring matches the shared server fixture',()=>{
  const rows=playlistMatches(fixture.seed,fixture.tracks,fixture.tolerance);
  assert.deepEqual(rows.map(r=>[r.spotifyId,r.score,r.timing]),fixture.expected);
  const unknown=rows.find(r=>r.spotifyId==='unknown');
  assert.deepEqual(unknown.assessment.missingComponents,['Energy','Danceability']);
  assert.equal(unknown.assessment.transition.rendered,false);
});
test('browser fallback is visibly not audio-validated',async()=>{
  const response=await recommendPlaylist(fixture.seed,fixture.tracks,fixture.tolerance);
  assert.equal(response.transport,'browser');
  assert.ok(response.recommendations.every(r=>r.assessment.transition.status==='not_evaluated'));
  assert.equal(transitionLabel({status:'plan_available'}),'Cue plan available · not rendered');
});
test('My Music keeps directional preference semantics',()=>{
  const rows=suggestions(fixture.seed,fixture.tracks,[]);
  assert.ok(rows.length);
  assert.ok(rows.every(r=>r.assessment.preferenceScope==='directional_playlist'));
});
