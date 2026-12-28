import {generate} from './mixEngine.js';
import {recordingRequest} from './recordingIdentity.js';

// IDs belong to playlist occurrences, not recordings (duplicates are valid).
let counter=0;
const newId=()=>globalThis.crypto?.randomUUID?.()||'entry-'+Date.now().toString(36)+'-'+(++counter);
export function withEntryIds(tracks, existing=[]){
  const used=new Set(existing.map(t=>t.entryId));
  return tracks.map(t=>{
    let id=t.entryId;
    if(typeof id!=='string'||!id||id.length>100||used.has(id)){
      do {id=newId();} while(used.has(id));
    }
    used.add(id);
    return {...t,entryId:id};
  });
}
export const pairKey=(a,b)=>a&&b?JSON.stringify([a.entryId,b.entryId]):null;
export const pairsFor=tracks=>tracks.slice(0,-1).map((a,i)=>({
  pairId:pairKey(a,tracks[i+1]),outgoing:recordingRequest(a),incoming:recordingRequest(tracks[i+1])
}));
export function restoreSet(value){
  const tracks=withEntryIds(value.tracks);
  const plans={};
  tracks.slice(0,-1).forEach((a,i)=>{
    const key=pairKey(a,tracks[i+1]);
    const saved=value.plans?.[key]??value.plans?.[i];
    if(saved&&typeof saved==='object')plans[key]=saved;
  });
  return {tracks,plans};
}
// Keep only plans for surviving directional adjacencies. No index carryover.
export const retainPlans=(tracks,plans)=>Object.fromEntries(pairsFor(tracks)
  .filter(p=>Object.hasOwn(plans,p.pairId)).map(p=>[p.pairId,plans[p.pairId]]));
export function generateMissing(tracks,style,plans){
  const generated=generate(tracks,style);
  return Object.fromEntries(pairsFor(tracks).map((p,i)=>[p.pairId,plans[p.pairId]??generated[i]]));
}
export const pairFingerprint=p=>JSON.stringify(p);
export function currentValidation(pair,results){
  const row=pair&&results[pair.pairId];
  return row&&row.fingerprint===pairFingerprint(pair)?row.result:null;
}
