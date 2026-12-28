// Recording identity is source-qualified, never inferred from title alone.
export function recordingRequest(t) {
  const split=String(t.name||'').split(' — ');
  return {
    spotifyId:t.spotifyId||null,
    catalogId:t.catalogId||null,
    audioId:t.audioId||null, // explicit user-supplied local ID, not a suggestion
    isrc:t.isrc||null,
    title:t.title||split[0]||'',
    artists:t.artists||split.slice(1).join(' — '),
    duration:Number.isFinite(t.duration)&&t.duration>0?t.duration:0
  };
}

export function mergeMetadata(track, match) {
  if(!match) return track;
  const validBpm=v=>Number.isFinite(v)&&v>0&&v<=300;
  const validKey=v=>/^(1[0-2]|[1-9])[AB]$/.test(v||'');
  const bpm=validBpm(track.bpm)?track.bpm:validBpm(match.bpm)?match.bpm:0;
  const key=validKey(track.key)?track.key:validKey(match.key)?match.key:'';
  const source=match.source||'Local catalog';
  const provenance={...track.metadataProvenance};
  if(!validBpm(track.bpm)&&validBpm(bpm)) provenance.bpm=match.metadataProvenance?.bpm||source;
  if(!validKey(track.key)&&validKey(key)) provenance.key=match.metadataProvenance?.key||source;
  for(const field of ['energy','danceability']){
    if(track[field]==null&&match[field]!=null) provenance[field]=match.metadataProvenance?.[field]||source;
  }
  return {...track,bpm,key,
    energy:track.energy??match.energy??null,
    danceability:track.danceability??match.danceability??null,
    catalogId:match.catalogId||(match.catalogMatch?match.spotifyId:undefined)||track.catalogId,
    catalogMatch:match.catalogMatch||track.catalogMatch,
    metadataProvenance:provenance,
    source:bpm!==track.bpm||key!==track.key?source:track.source
  };
}

export const audioStatusLabel=resolution=>({
  linked:'Local audio · linked',
  candidate:'Local version · review',
  ambiguous:'Multiple local versions · review',
  unavailable:'Metadata only · no local audio',
  offline:'Local audio not checked'
}[resolution?.status]||'Local audio not checked');

export function applyAudioResolution(track,resolution) {
  const next={...track,audioResolution:resolution};
  if(resolution?.status!=='linked'||!resolution.metadata)return next;
  const {bpm,key,bpmSource,keySource}=resolution.metadata;
  const provenance={...track.metadataProvenance};
  if(!(track.bpm>0)&&Number.isFinite(bpm)&&bpm>0&&bpm<=300){
    next.bpm=Math.round(bpm*10)/10; provenance.bpm=bpmSource;
  }
  if(!track.key&&/^(1[0-2]|[1-9])[AB]$/.test(key||'')){
    next.key=key;provenance.key=keySource;
  }
  next.metadataProvenance=provenance;
  return next;
}
