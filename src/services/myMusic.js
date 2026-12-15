import {playlistMatches} from './playlistMix.js';

export const id = t => t.spotifyId || t.name;
export const artist = t => String(t.artists || t.name.split(' — ')[1] || '').split(/[,;]/)[0].trim();
const clean = s => s.toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}]/gu,'');
const title = s => clean(s.split(/\s*\(lyrics\)/i)[0]);
export const recording = (t, audio) => audio.find(a =>
  clean(a.artist || '') && clean(a.artist) === clean(artist(t)) &&
  title(a.title || '') === title(t.name.split(' — ')[0]));
export const ready = t => t.bpm > 0 && /^(1[012]|[1-9])[AB]$/.test(t.key);
export function library(tracks, extras) {
  const all = new Map();
  for (const t of [...tracks,...extras]) {
    const prev = all.get(id(t));
    if (!prev || (!ready(prev) && ready(t))) all.set(id(t), t);
  }
  return [...all.values()];
}

export function suggestions(seed, pool, votes) {
  if (!seed || !ready(seed)) return [];
  const known = new Set(votes.filter(v=>v.good).flatMap(v=>[clean(artist(v.a)),clean(artist(v.b))]).filter(Boolean));
  const rated = new Set(votes.filter(v=>songKey(v.a)===songKey(seed)).map(v=>songKey(v.b)));
  const candidates = pool.filter(t=>ready(t) && !rated.has(songKey(t)) &&
    clean(t.name)!==clean(seed.name) &&
    !(Number.isFinite(seed.energy) && Number.isFinite(t.energy) && Math.abs(seed.energy-t.energy)>0.25));
  return playlistMatches(seed,candidates,Math.min(4,seed.bpm*.03))
    .filter(t=>t.score>=72)
    .map(t=>({...t,familiar:known.has(clean(artist(t)))}))
    .sort((a,b)=>b.score-a.score+6*(Number(b.familiar)-Number(a.familiar)));
}

// Match credits across playlist and catalog spellings, keeping remix labels.
export function songKey(t) {
  const name=t.name.split(' — ')[0].replace(/\s*[(\[](?:feat\.?|ft\.?)\s+[^)\]]+[)\]]/gi,'');
  return JSON.stringify([clean(name),clean(artist(t))]);
}
export const pairKey = (a,b) => JSON.stringify([songKey(a),songKey(b)]);
export function importPairs(input,votes) {
  const songs=new Map();
  const pairs=new Map();
  for(const line of input.split(/\r?\n/).filter(s=>s.trim())) {
    const parts=line.split(/→|->/).map(s=>s.trim());
    if(parts.length!==2 || parts.some(s=>!/^.+ — .+$/.test(s)))
      throw Error('Use Title — Artist → Title — Artist on each line.');
    const [a,b]=parts.map(name=>{
      const t={name};
      const key=songKey(t);
      if(!songs.has(key))songs.set(key,t);
      return songs.get(key);
    });
    if(a===b)throw Error('Choose two different songs.');
    pairs.set(pairKey(a,b),{a,b,good:true});
  }
  return [...pairs.values(),...votes.filter(v=>!pairs.has(pairKey(v.a,v.b)))];
}
