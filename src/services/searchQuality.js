export function normalize(value = '') {
  return String(value || '')
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/\bfe!n\b/g, 'fein')
    .replace(/['’]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ');
}

const blockedProviders = new Set([
  'stingray music',
  'stingray music karaoke',
  'ringtone track masters',
  '2013 ringtone legends',
  '2014 ringtone legends',
  'the backing tracks',
  'original backing tracks',
  'karaokepro',
  'jmkaraoke'
]);

function artistNames(track) {
  return String(track.artists || '')
    .split(/[;,]/)
    .map(normalize)
    .filter(Boolean);
}

export function rejectionReason(track) {
  const title = normalize(track.title || track.name);
  const artists = normalize(track.artists);

  if (artistNames(track).some(a => blockedProviders.has(a))) {
    return 'blocked_provider';
  }

  if (/\b(ringtone|ringtones)\b/.test(artists)) {
    return 'ringtone_provider';
  }

  if (/\b(backing tracks?|karaoke|tribute|soundalike|sound alike|originally performed by|made famous by|in the style of|cover version|sped up|slowed|nightcore)\b/.test(title + ' ' + artists)) {
    return 'unwanted_recording';
  }

  if (/\b(ringtone version|ringtone edit|ringtone mix|phone ringtone)\b/.test(title)) {
    return 'ringtone';
  }

  return null;
}

function cleanTitle(track) {
  return normalize(track.title || track.name)
    .replace(/\b(feat|featuring|ft)\b.*$/, '')
    .trim();
}

function recordingTitle(track) {
  return normalize(track.title || track.name)
    .replace(/\b(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?$/, '')
    .replace(/\boriginal version$/, '')
    .trim();
}

function artistIdentity(track) {
  const ids = (track.artistIds || []).filter(Boolean);

  return ids.length
    ? [...new Set(ids)].sort().join('|')
    : [...new Set(artistNames(track))].sort().join('|');
}

export function sameRecording(a, b) {
  if (a.spotifyId && a.spotifyId === b.spotifyId) {
    return true;
  }

  const isrcA = String(a.isrc || '').trim().toUpperCase();
  const isrcB = String(b.isrc || '').trim().toUpperCase();

  const titleA = recordingTitle(a);
  const titleB = recordingTitle(b);

  if (!titleA || titleA !== titleB) return false;

  const durationA = Number(a.duration);
  const durationB = Number(b.duration);

  const durationMatch =
    durationA > 0 &&
    durationB > 0 &&
    Math.abs(durationA - durationB) <= 5;

  if (!durationMatch) return false;

  if (isrcA && isrcB) {
    return isrcA === isrcB;
  }

  // Without matching ISRCs, retain separate Spotify IDs.
  return false;
}

export function relevance(query, track) {
  const q = normalize(query);
  const title = normalize(track.title || track.name);
  const clean = cleanTitle(track);
  const artists = normalize(track.artists);

  const tokens = q.split(' ').filter(Boolean);
  const artistTokens = new Set(artists.split(' '));

  let score = 0;

  if (title === q || clean === q) {
    score = 200;
  }

  if (q === title + ' ' + artists ||
      q === artists + ' ' + title) {
    score = Math.max(score, 300);
  }

  for (let i = 1; i < tokens.length; i++) {
    const left = tokens.slice(0, i).join(' ');
    const right = tokens.slice(i).join(' ');

    for (const [tq, aq] of [[left, right], [right, left]]) {
      if (!aq.split(' ').every(t => artistTokens.has(t))) {
        continue;
      }

      if (clean === tq) {
        score = Math.max(score, 280);
      } else if (title.startsWith(tq + ' ')) {
        score = Math.max(score, 220);
      }
    }
  }

  if (title.startsWith(q + ' ')) {
    score = Math.max(score, 160);
  }

  if (title.includes(q)) {
    score = Math.max(score, 100);
  }

  if (artists === q) {
    score = Math.max(score, 120);
  }

  const rawQuery = query.trim().toLowerCase();

  const literalTitle = String(track.title || '')
    .replace(/\s*\(feat(?:uring)?\.?\s+.*$/i, '')
    .trim()
    .toLowerCase();

  if (rawQuery.includes('!') && literalTitle === rawQuery) {
    score = Math.max(score, 350);
  }

  if (/\b(remix|remaster|remastered|live|instrumental|radio edit|extended mix|re recorded|original version)\b/.test(title)) {
    score -= 15;
  }

  return score;
}


function exactArtistMatch(query, track) {
  const q = normalize(query);
  const title = cleanTitle(track);

  return artistNames(track).some(artist =>
    q === artist + ' ' + title ||
    q === title + ' ' + artist
  );
}

function directlyRelevant(query, track) {
  const q = normalize(query);

  if (!q) return false;

  const title = normalize(track.title || track.name);
  const artists = normalize(track.artists);

  const tokens = q.split(' ').filter(Boolean);
  const words = new Set(
    (title + ' ' + artists).split(' ')
  );

  return tokens.every((token, index) =>
    words.has(token) ||
    (
      index === tokens.length - 1 &&
      [...words].some(word => word.startsWith(token))
    )
  );
}

function similarRelease(a, b) {
  if (sameRecording(a, b)) return true;

  if (normalize(a.title) !== normalize(b.title)) {
    return false;
  }

  const artistsA = (a.artistIds || []).filter(Boolean);
  const artistsB = (b.artistIds || []).filter(Boolean);

  if (!artistsA.length || !artistsB.length) {
    return false;
  }

  if (artistIdentity(a) !== artistIdentity(b)) {
    return false;
  }

  // Keep clean and explicit versions separate.
  if (typeof a.explicit !== 'boolean' ||
      typeof b.explicit !== 'boolean' ||
      a.explicit !== b.explicit) {
    return false;
  }

  const da = Number(a.duration);
  const db = Number(b.duration);

  return da > 0 &&
    db > 0 &&
    Math.abs(da - db) <= 2;
}

export function groupSearchResults(tracks) {
  const groups = [];

  for (const track of tracks) {
    const previous = groups.find(group =>
      similarRelease(group, track)
    );

    if (previous) {
      if (previous.spotifyId !== track.spotifyId &&
          !previous.alternateReleases.some(
            t => t.spotifyId === track.spotifyId
          )) {
        previous.alternateReleases.push(track);
      }
      continue;
    }

    groups.push({
      ...track,
      alternateReleases: []
    });
  }

  return groups;
}

export function rankSearchResults(query, tracks) {
  const ranked = tracks
    .filter(t => !rejectionReason(t))
    .map((track, index) => ({
      track,
      index,
      direct: directlyRelevant(query, track),
      score: relevance(query, track) +
        (exactArtistMatch(query, track) ? 100 : 0)
    }))
    .sort((a, b) =>
      b.score - a.score ||
      a.index - b.index
    );

  const direct = ranked.filter(item => item.direct);

  // When genuine query matches exist, suppress
  // unrelated Spotify suggestions.
  const selected = direct.length
    ? direct
    : ranked;

  return groupSearchResults(
    selected.map(item => item.track)
  );
}
