import {camelot} from './spotify.js';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const norm=s=>String(s||'').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]/g,'');
let last=0;
async function json(url){
 const delays=[2000,4000,8000,16000,32000];
 for(let i=0;i<=delays.length;i++){
  let r;
  try{
   r=await fetch(url,{
    signal:AbortSignal.timeout(15000)
   });
  }catch(e){
   if(i===delays.length)throw e;
   await sleep(delays[i]);
   continue;
  }
  if(r.status===404)return null;
  if(r.ok)return r.json();
  if(![429,500,502,503,504].includes(r.status)
     ||i===delays.length)
   throw Error('HTTP '+r.status);
  const header=r.headers.get('Retry-After');
  const retry=header===null?0:
   Number.isFinite(Number(header))
    ?Number(header)*1000
    :Math.max(0,Date.parse(header)-Date.now());
  await sleep(Math.max(delays[i],retry||0));
 }
}
async function lookup(t){
 const [title,artists]=t.name.split(' — ');if(!title||!artists||!t.duration)return null;
 const artist=artists.split(', ')[0],esc=s=>s.replace(/["\\]/g,' ');
 const cache='mixlab-archive-v1:'+t.spotifyId;
 try{const c=JSON.parse(localStorage.getItem(cache));if(c?.bpm||c?.key)return c;
    if(c?.missingUntil>Date.now())return null;}catch{}
 await sleep(Math.max(0,2200-(Date.now()-last)));last=Date.now();
 const q='recording:"'+esc(title)+'" AND artist:"'+esc(artist)+'"';
 const d=await json('https://musicbrainz.org/ws/2/recording?fmt=json&limit=25&query='+encodeURIComponent(q));
 const matches=(d?.recordings||[]).filter(r=>norm(r.title)===norm(title)&&r['artist-credit']?.some(a=>norm(a.name||a.artist?.name)===norm(artist))&&r.length&&Math.abs(r.length/1000-t.duration)<=3);
 const missing=()=>{
      try{
       localStorage.setItem(cache,JSON.stringify({
        missingUntil:Date.now()+86400000
       }));
      }catch{}
      return null;
     };
     if(matches.length!==1)return missing();
 const a=await json('https://acousticbrainz.org/'+matches[0].id+'/low-level');if(!a)return missing();
 const tempo=Number(a.rhythm?.bpm),ton=a.tonal||{},pitch=['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'].indexOf(ton.key_key);
 const f={bpm:tempo>0&&tempo<=300?Math.round(tempo*10)/10:0,key:camelot(pitch,ton.key_scale==='major'?1:ton.key_scale==='minor'?0:-1),source:'AcousticBrainz archive · estimated'};
 if(f.bpm||f.key){try{localStorage.setItem(cache,JSON.stringify(f));}catch{}return f;}return null;
}
export async function enrichTracks(tracks,progress){
 let updated=0,errors=0,done=0;const next=[],total=tracks.filter(t=>t.spotifyId&&(!t.bpm||!t.key)).length;
 for(const t of tracks){
 if(!t.spotifyId||(t.bpm&&t.key)){next.push(t);continue;}
 let f=null;try{f=await lookup(t);errors=0;}catch{errors++;}
 const bpm=t.bpm||f?.bpm||0,key=t.key||f?.key||'';
 if(bpm!==t.bpm||key!==t.key){updated++;next.push({...t,bpm,key,source:f?.source||t.source});}else next.push(t);
 progress?.(++done,total);
 if(errors>=3){next.push(...tracks.slice(next.length));break;}
 }
 return {tracks:next,updated,warning:errors>=3?'Archive unavailable after repeated request errors. Retry later.':'Unmatched or ambiguous recordings remain unknown.'};
}
