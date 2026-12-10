import * as spotify from './spotify.js';
import * as catalog from './localCatalog.js';

export async function search(query, signal) {
  let warning = '';

  if (spotify.connected()) {
    try {
      const results = await spotify.searchTracks(query, signal);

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
