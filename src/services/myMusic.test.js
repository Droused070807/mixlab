import {test} from 'node:test';
import assert from 'node:assert/strict';
import {library,recording,suggestions} from './myMusic.js';

const a={name:'A — One',bpm:120,key:'1A',energy:0.5};
const b={...a,name:'B — Two',key:'12A'};
const c={...a,name:'C — Three'};
test('filters tempo, energy and key and adjusts half time',()=>{
  const bad=[{...b,key:'3A'},{...b,bpm:125},{...b,energy:0.9},{...b,key:''}];
  assert.deepEqual(suggestions(a,bad,[]),[]);
  assert.equal(suggestions(a,[{...b,bpm:60}],[])[0].timing,'Double-time');
});
test('directional skips and artist preference',()=>{
  assert.equal(suggestions(a,[a,b,c],[])[0].name,c.name);
  assert.equal(suggestions(a,[a,b,c],[{a:{...c,name:'D — Four'},b,good:true}])[0].name,b.name);
  assert.equal(suggestions(a,[b],[{a,b,good:false}]).length,0);
  assert.equal(suggestions(b,[a],[{a,b,good:false}]).length,1);
});
test('deduplicate and require artist and title',()=>{
  assert.deepEqual(library([a],[a,b]),[a,b]);
  const audio=[{title:'A (Lyrics) - Channel',artist:'One'}];
  assert.equal(recording(a,audio),audio[0]);
  assert.equal(recording({...a,name:'A — Two'},audio),undefined);
});
import {importPairs} from './myMusic.js';
test('past mixes retain direction, multiple exits and remix names across imports',()=>{
  const input='A — One → B — Two\nA — One → C — Three';
  const votes=importPairs(input,importPairs(input,[]));
  assert.equal(votes.length,2);
  const remix={...b,name:'B (FISHER Remix) — Two'};
  const result=suggestions({...a,spotifyId:'1',name:'A — One, Guest'},[{...b,spotifyId:'2'},c,remix],votes);
  assert.deepEqual(result.map(t=>t.name),[remix.name]);
  assert.equal(result[0].familiar,true);
  assert.throws(()=>importPairs('broken',votes));
});
