import * as spotify from './spotify.js';
import * as catalog from './localCatalog.js';
import { rankSearchResults } from './searchQuality.js';

function checkAbort(signal) {
  if (signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError');
  }
}

export async function search(query, signal) {
  let warning = '';

  checkAbort(signal);

  if (spotify.connected()) {
    try {
      const raw = await spotify.searchTracks(query, signal);

      checkAbort(signal);

      const results = rankSearchResults(query, raw);

      if (results.length) {
        let tracks = results;

        try {
          const allReleases = results.flatMap(track => [
            track,
            ...(track.alternateReleases || [])
          ]);

          const enriched = await catalog.metadata(
            allReleases, signal
          );

          checkAbort(signal);

          const byId = new Map(
            enriched.tracks.map(t => [t.spotifyId, t])
          );

          tracks = results.map(track => ({
            ...(byId.get(track.spotifyId) || track),
            alternateReleases: (
              track.alternateReleases || []
            ).map(alt => byId.get(alt.spotifyId) || alt)
          }));
        } catch (error) {
          checkAbort(signal);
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
      }

      warning = raw.length
        ? 'No usable Spotify recordings. Using local search.'
        : 'No Spotify results. Using local search.';

    } catch (error) {
      checkAbort(signal);

      warning =
        error.message + ' · Using local search.';
    }

  } else {
    warning =
      'Connect Spotify for live search and album artwork.';
  }

  checkAbort(signal);

  if (!import.meta.env.DEV) {
    return {
      tracks: [],
      provider: 'Spotify',
      warning: warning.replace(
        /Using local search\./g,
        'Local catalog unavailable here.'
      ),
      popularityAvailable: false
    };
  }

  const data = await catalog.search(query, signal);

  checkAbort(signal);

  return {
    ...data,
    provider: 'Local catalog',
    warning,
    popularityAvailable: false
  };
}
