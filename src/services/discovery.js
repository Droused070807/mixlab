import * as spotify from './spotify.js';
import * as catalog from './localCatalog.js';


function deduplicateRecordings(tracks) {
  const ids = new Set();
  const recordings = new Set();

  return tracks.filter(track => {
    const id = track.spotifyId;
    const isrc = (track.isrc || '').trim().toUpperCase();

    const title = (track.title || track.name || '')
      .normalize('NFKC').toLowerCase().trim();

    const artists = (track.artistIds || []).join(';');

    const signature = isrc
      ? [isrc, title, artists].join('|')
      : null;

    if (id && ids.has(id)) return false;

    if (signature && recordings.has(signature)) {
      return false;
    }

    if (id) ids.add(id);
    if (signature) recordings.add(signature);

    return true;
  });
}

export async function search(query, signal) {
  let warning = '';

  if (spotify.connected()) {
    try {
      const results = deduplicateRecordings(
        await spotify.searchTracks(query, signal)
      );

      if (signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError');
      }

      let tracks = results;

      try {
        const enriched = await catalog.metadata(results, signal);
        tracks = enriched.tracks;
      } catch (error) {
        if (signal?.aborted) throw error;
        warning = 'Local BPM/key lookup unavailable.';
      }

      return {
        tracks,
        provider: 'Spotify',
        warning,
        popularityAvailable: tracks.some(
          t => Number.isFinite(t.popularity)
        )
      };

    } catch (error) {
      if (signal?.aborted) throw error;
      warning = error.message + ' · Using local search.';
    }
  } else {
    warning = 'Connect Spotify for live search and album artwork.';
  }

  const data = await catalog.search(query, signal);

  return {
    ...data,
    provider: 'Local catalog',
    warning,
    popularityAvailable: false
  };
}
