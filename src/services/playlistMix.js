const validKey=k=>/^(?:[1-9]|1[012])[AB]$/.test(k||'');
const validBpm=v=>Number.isFinite(v)&&v>0&&v<=300;
export function harmonic(a, b) {
  if (!validKey(a) || !validKey(b)) return 0;

  if (a === b) return 1;

  const x = parseInt(a);
  const y = parseInt(b);

  if (x === y) return 0.95;

  if (
    a.slice(-1) === b.slice(-1) &&
    [1, 11].includes(Math.abs(x - y))
  ) return 0.9;

  return 0;
}

export function playlistMatches(seed, tracks, tolerance = 6) {
  if (!validBpm(seed?.bpm) || !validKey(seed?.key) || !(tolerance>0 && tolerance<=15)) return [];

  const seen = new Set();

  return tracks.filter(t =>
    (t.spotifyId || t.name) !== (seed.spotifyId || seed.name) &&
    t.name !== seed.name &&
    validBpm(t.bpm) &&
    validKey(t.key)
  ).map(t => {
    const tempos = [
      [t.bpm, 'Normal'],
      [t.bpm * 2, 'Double-time'],
      [t.bpm / 2, 'Half-time']
    ];

    tempos.sort((a, b) =>
      Math.abs(a[0] - seed.bpm) -
      Math.abs(b[0] - seed.bpm)
    );

    const [adjusted, timing] = tempos[0];
    const difference = Math.abs(adjusted - seed.bpm);
    const keyScore = harmonic(seed.key, t.key);

    if (!keyScore || difference > tolerance) return null;

    const tempoScore = 1 - difference / tolerance;

    const has = field => [seed[field],t[field]].every(v=>Number.isFinite(v)&&v>=0&&v<=1);
    const similarity = field => has(field)?1-Math.abs(seed[field]-t[field]):0.5;
    const components={Tempo:100*tempoScore,Harmony:100*keyScore,
      Energy:100*similarity('energy'),Danceability:100*similarity('danceability')};
    const missingComponents=[['Energy','energy'],['Danceability','danceability']]
      .filter(([,field])=>!has(field)).map(([label])=>label);

    const score = 100 * (
      0.40 * tempoScore +
      0.40 * keyScore +
      0.15 * similarity('energy') +
      0.05 * similarity('danceability')
    );

    return {
      ...t,
      title: t.title || t.name.split(' — ')[0],
      artists: t.artists || t.name.split(' — ').slice(1).join(' — '),
      score: Math.round(score * 10) / 10,
      bpmDifference: Math.round(difference * 100) / 100,
      timing,
      harmonicCompatibility: keyScore,
      metadataComponents:components,
      missingComponents,
      assessment:{
        engine:'playlist_metadata',requestedEngine:'playlist_metadata',
        scoreBasis:'metadata_heuristic',compatibilityScore:Math.round(score*10)/10,
        rankScore:Math.round(score*10)/10,discoveryScore:null,components,missingComponents,
        preferenceScope:'none',eligible:true,fallback:false,experimental:false,reasonCodes:[],
        transition:{status:'not_evaluated',rendered:false,audioId:null}
      }
    };
  }).filter(Boolean)
    .sort((a, b) => b.score - a.score)
    .filter(t => {
      const id = t.spotifyId || t.name;
      if (seen.has(id)) return false;
      seen.add(id);
      return true;
    })
    .slice(0, 30);
}
