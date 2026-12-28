import {playlistMatches} from './playlistMix.js';
import {mergeMetadata,recordingRequest,applyAudioResolution} from './recordingIdentity.js';
async function request(path, options = {}) {
  if (!import.meta.env?.DEV) {
    throw Error('Local catalog is available in development only.');
  }

  const response = await fetch('/catalog-api/api/' + path, {
    ...options,
    signal: options.signal || AbortSignal.timeout(20000)
  });

  if (!response.ok) {
    throw Error('Catalog request failed: ' + response.status);
  }

  return response.json();
}

export const health = () => request('health');

export const search = (q, signal) =>
  request('search?' + new URLSearchParams({
    q, limit: 50
  }), {signal});

export async function requestRecommendations(body,signal) {
  const response=await request('recommendations',{
    method:'POST',headers:{'Content-Type':'application/json'},signal,
    body:JSON.stringify(body)
  });
  if(response.contractVersion!=='1.0'||response.scope!==body.scope||!Array.isArray(response.recommendations))
    throw Error('Unsupported recommendation response');
  return response;
}

export const recommend = (id,tolerance=6,signal,preferences={},seed) =>
  requestRecommendations({scope:'catalog',id,tolerance,limit:30,...preferences,seed},signal);

export async function recommendPlaylist(seed,tracks,tolerance,signal) {
  try {
    if(tracks.length>1000) throw Error('Use browser for large playlist');
    const response=await requestRecommendations({scope:'playlist',seed,tracks,tolerance},signal);
    // Keep client-only artwork, identity and provenance fields on playlist rows.
    const originals=new Map(tracks.map(t=>[JSON.stringify([t.spotifyId||null,t.name]),t]));
    return {...response,recommendations:response.recommendations.map(row=>({
      ...originals.get(JSON.stringify([row.spotifyId||null,row.name])),...row
    }))};
  } catch(e) {
    if(signal?.aborted) throw e;
    return {contractVersion:'1.0',scope:'playlist',source:seed,
      recommendations:playlistMatches(seed,tracks,tolerance),
      transport:'browser',warning:'Local API unavailable; metadata scored in browser. Audio not evaluated.'};
  }
}

export const recommendAudio=(audioId,mode,votes,signal)=>
  requestRecommendations({scope:'audio',audioId,mode,votes},signal);

export async function metadata(tracks, signal) {
  const ids = [...new Set(tracks
    .filter(t => t.spotifyId)
    .map(t => t.spotifyId))];

  const found = new Map();
  let catalogUnavailable=false;

  try {
  for (let i = 0; i < ids.length; i += 1000) {
    const result = await request('metadata', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ids: ids.slice(i, i + 1000)}),
      signal
    });

    for (const track of result.tracks) {
      found.set(track.spotifyId, {...track,catalogMatch:'exact_id'});
    }
  }

  } catch(e) {if(signal?.aborted)throw e;catalogUnavailable=true;}

  const withRecordingIds = tracks.filter(t =>
    t.spotifyId && t.isrc && (!t.bpm || !t.key) &&
    !found.has(t.spotifyId)
  );

  try {
  for (let i = 0; i < withRecordingIds.length; i += 1000) {
    const result = await request('metadata/verified', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({tracks: withRecordingIds.slice(i, i + 1000)
        .map(t => ({spotifyId: t.spotifyId, isrc: t.isrc}))}),
      signal
    });
    for (const match of result.tracks) {
      found.set(match.spotifyId, {...match,catalogMatch:'verified_isrc'});
    }
  }


  } catch(e) {if(signal?.aborted)throw e;catalogUnavailable=true;}

  const unresolved = tracks.filter(t =>
    t.spotifyId &&
    (!t.bpm || !t.key) &&
    !found.has(t.spotifyId) &&
    Number.isFinite(t.duration) &&
    t.duration > 0 &&
    t.duration <= 86400 &&
    t.name &&
    t.name.length <= 500
  );

  for (let i = 0; !catalogUnavailable && i < unresolved.length; i += 50) {
    try {
      const result = await request('match', {
        signal,
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          tracks: unresolved.slice(i, i + 50).map(t => ({
            spotifyId: t.spotifyId,
            name: t.name,
            duration: t.duration
          }))
        })
      });

      for (const item of result.results) {
        if (item.status === 'candidate_match') {
          found.set(item.spotifyId, {...item.match,catalogMatch:'metadata_candidate'});
        }
      }
    } catch (e) {
      if (signal?.aborted) throw e;
      catalogUnavailable=true;
      console.warn('Alternate recording lookup failed', e);
      break;
    }
  }

  let updated = 0;


  const next = tracks.map(t => {
    const match = found.get(t.spotifyId);
    if (!match) return t;
    const merged=mergeMetadata(t,match);
    if(merged.bpm!==t.bpm||merged.key!==t.key) updated++;
    return merged;
  });

  return {tracks: next, updated,catalogUnavailable};
}

export async function resolveAudio(tracks, signal) {
  const resolved=[];
  for(let i=0;i<tracks.length;i+=100){
    const batch=tracks.slice(i,i+100);
    const result=await request('audio/resolve',{
      method:'POST',headers:{'Content-Type':'application/json'},signal,
      body:JSON.stringify({tracks:batch.map(recordingRequest)})
    });
    if(result.results?.length!==batch.length) throw Error('Invalid audio resolution response');
    resolved.push(...batch.map((t,j)=>applyAudioResolution(t,result.results[j])));
  }
  return resolved;
}

// Audio availability does not depend on DuckDB being present, and metadata
// remains usable if the local audio server is offline.
export async function enrichAndResolve(tracks, signal) {
  let result={tracks,updated:0,catalogUnavailable:false};
  try { result={...result,...await metadata(tracks,signal)}; }
  catch(e){ if(signal?.aborted)throw e;result.catalogUnavailable=true; }
  try { result.tracks=await resolveAudio(result.tracks,signal); }
  catch(e){ if(signal?.aborted)throw e;result.tracks=result.tracks.map(t=>({...t,audioResolution:{status:'offline'}})); }
  result.updated=result.tracks.filter((t,i)=>t.bpm!==tracks[i].bpm||t.key!==tracks[i].key).length;
  return result;
}


export async function profile(tracks, signal) {
  return request('profile', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    signal,
    body: JSON.stringify({
      tracks: tracks
        .filter(t => t.spotifyId)
        .slice(0, 1000)
        .map(t => ({
          spotifyId: t.spotifyId,
          catalogId: t.catalogId || null,
          name: t.name || '',
          artists: t.artists || ''
        }))
    })
  });
}

export async function personalizedRecommend(id,tolerance,tracks,strength,signal,preferences={},seed) {
  return requestRecommendations({
    scope:'catalog',id,tolerance,limit:30,strength,...preferences,seed,
    tracks:tracks.filter(t=>t.spotifyId).slice(0,1000).map(t=>({
      spotifyId:t.spotifyId,catalogId:t.catalogId||null,name:t.name||'',artists:t.artists||''
    }))
  },signal);
}

export async function validateTransitions(pairs,signal,onBatch=()=>{}){
  for(let i=0;i<pairs.length;i+=50){
    const batch=pairs.slice(i,i+50);
    const result=await request('audio/transitions/plan',{
      method:'POST',headers:{'Content-Type':'application/json'},signal,
      body:JSON.stringify({pairs:batch})
    });
    if(result.contractVersion!=='1.0'||result.results?.length!==batch.length||
      result.results.some((r,j)=>r.pairId!==batch[j].pairId))
      throw Error('Invalid transition plan response');
    onBatch(batch,result.results);
  }
}
