async function request(path, options = {}) {
  if (!import.meta.env.DEV) {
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

export const recommend = (
  id, tolerance = 6, signal, preferences = {}
) =>
  request('recommend?' + new URLSearchParams({
    id, tolerance, limit: 30, ...preferences
  }), {signal});

export async function metadata(tracks, signal) {
  const ids = [...new Set(tracks
    .filter(t => t.spotifyId && (!t.bpm || !t.key))
    .map(t => t.spotifyId))];

  const found = new Map();

  for (let i = 0; i < ids.length; i += 1000) {
    const result = await request('metadata', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ids: ids.slice(i, i + 1000)}),
      signal
    });

    for (const track of result.tracks) {
      found.set(track.spotifyId, track);
    }
  }

  const withRecordingIds = tracks.filter(t =>
    t.spotifyId && t.isrc && (!t.bpm || !t.key) &&
    !found.has(t.spotifyId)
  );

  for (let i = 0; i < withRecordingIds.length; i += 1000) {
    const result = await request('metadata/verified', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({tracks: withRecordingIds.slice(i, i + 1000)
        .map(t => ({spotifyId: t.spotifyId, isrc: t.isrc}))}),
      signal
    });
    for (const match of result.tracks) {
      found.set(match.spotifyId, match);
    }
  }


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

  for (let i = 0; i < unresolved.length; i += 50) {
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
          found.set(item.spotifyId, item.match);
        }
      }
    } catch (e) {
      if (signal?.aborted) throw e;
      console.warn('Alternate recording lookup failed', e);
      break;
    }
  }

  let updated = 0;


  const next = tracks.map(t => {
    const match = found.get(t.spotifyId);
    if (!match || (t.bpm && t.key)) return t;

    updated++;

    return {
      ...t,
      bpm: t.bpm || match.bpm,
      key: t.key || match.key,
      energy: match.energy ?? t.energy ?? null,
      danceability: match.danceability ?? t.danceability ?? null,
      source: match.source || 'Local catalog',
      catalogId: match.catalogId || match.spotifyId
    };
  });

  return {tracks: next, updated};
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

export async function personalizedRecommend(
  id,
  tolerance,
  tracks,
  strength,
  signal,
  preferences = {}
) {
  return request('recommend/personalized', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    signal,
    body: JSON.stringify({
      ...preferences,
      id,
      tolerance,
      limit: 30,
      strength,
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
