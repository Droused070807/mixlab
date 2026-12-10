from functools import lru_cache

import re
import unicodedata

@lru_cache(maxsize=200000)
def normalize(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"['’]", "", value)
    return " ".join(re.sub(r"[^\w]+", " ", value).split())


@lru_cache(maxsize=100000)
def base_title(value):
    value = normalize(value)

    value = re.sub(
        r"\b(karaoke|tribute|cover version|"
        r"instrumental|remastered|remaster|"
        r"radio edit|extended mix|club mix|"
        r"original version|original mix|original edit|"
        r"vocal edit|vocal mix|album version|"
        r"single version|radio version|"
        r"remix|sped up|slowed|live version|"
        r"originally performed by|made famous by)\b.*$",
        "", value
    )

    return value.strip()


@lru_cache(maxsize=100000)
def artist_set(value):
    return frozenset({
        normalize(a)
        for a in re.split(r"[;,]", value or "")
        if normalize(a)
    })


BLOCKED_PROVIDERS = frozenset({
    "stingray music",
    "stingray music karaoke",
    "ringtone track masters",
    "2013 ringtone legends",
    "2014 ringtone legends",
    "the backing tracks",
    "original backing tracks",
    "karaokepro",
    "jmkaraoke",
})

@lru_cache(maxsize=100000)
def blocked_provider(value):
    return bool(artist_set(value) & BLOCKED_PROVIDERS)


def rejection_reason(source, candidate,
                     remixes=True,
                     instrumentals=False,
                     live=False):

    title = normalize(candidate["title"])
    artists = normalize(candidate["artists"])

    if blocked_provider(candidate["artists"]):
        return "blocked_provider"

    if re.search(r"\b(ringtone|ringtones)\b", artists):
        return "ringtone_provider"

    if re.search(
        r"\b(backing track|backing tracks)\b",
        title + " " + artists
    ):
        return "backing_track"

    if re.search(
        r"\b(ringtone version|ringtone edit|"
        r"ringtone mix|phone ringtone)\b",
        title
    ):
        return "ringtone"

    blocked = (
        r"\b(karaoke|tribute|soundalike|"
        r"sound alike|originally performed by|"
        r"made famous by|in the style of|"
        r"cover version|sped up|slowed|nightcore)\b"
    )

    if re.search(blocked, title + " " + artists):
        return "unwanted_recording"

    if same_recording(source, candidate):
        return "same_song"

    if not remixes and re.search(
        r"\b(remix|club mix|extended mix)\b", title
    ):
        return "remix"

    if not instrumentals and re.search(
        r"\binstrumental\b", title
    ):
        return "instrumental"

    if not live and re.search(
        r"\b(live version|live at|live from|live recording)\b",
        title
    ):
        return "live"

    if not live and re.search(
        r"[\(\-–]\s*live\s*[\)]?$",
        candidate["title"], re.I
    ):
        return "live"

    return None


def explain(source, candidate, adjusted, difference, key_score):
    reasons = []

    if key_score == 1:
        reasons.append("Same Camelot key")
    elif key_score == 0.95:
        reasons.append("Relative major/minor key")
    else:
        reasons.append("Adjacent Camelot key")

    reasons.append(f"{difference:.2f} BPM difference")

    if candidate["timing"] != "Normal":
        reasons.append(candidate["timing"] + " alignment")

    if artist_set(source["artists"]) & artist_set(candidate["artists"]):
        reasons.append("Shared artist")

    adjustment = (
        (source["bpm"] / adjusted - 1) * 100
        if adjusted > 0 else 0
    )

    return reasons, round(adjustment, 2)


@lru_cache(maxsize=100000)
def recording_title(value):
    title = base_title(value)

    # Remove common credited version suffixes.
    title = re.sub(
        r"\b(feat|featuring|ft)\b.*$", "", title
    )

    return title.strip()


def same_recording(a, b):
    if a.get("spotifyId") and a.get("spotifyId") == b.get("spotifyId"):
        return True

    aa = artist_set(a.get("artists"))
    ba = artist_set(b.get("artists"))

    if not aa.intersection(ba):
        return False

    at = recording_title(a.get("title"))
    bt = recording_title(b.get("title"))

    if at and at == bt:
        return True

    credited = aa.union(ba)

    def strip_credit(title, original):
        if not re.search(
            r"\b(vocal edit|vocal mix|original mix|remix)\b",
            normalize(original)
        ):
            return title

        for artist in sorted(credited, key=len, reverse=True):
            for suffix in (artist + "s", artist):
                if title.endswith(" " + suffix):
                    return title[:-len(suffix)].strip()

        return title

    at = strip_credit(at, a.get("title"))
    bt = strip_credit(bt, b.get("title"))

    return bool(at and at == bt)
