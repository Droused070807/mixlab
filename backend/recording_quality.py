import re
import unicodedata

def normalize(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"['’]", "", value)
    return " ".join(re.sub(r"[^\w]+", " ", value).split())


def base_title(value):
    value = normalize(value)

    value = re.sub(
        r"\b(karaoke|tribute|cover version|"
        r"instrumental|remastered|remaster|"
        r"radio edit|extended mix|club mix|"
        r"remix|sped up|slowed|live version|"
        r"originally performed by|made famous by)\b.*$",
        "", value
    )

    return value.strip()


def artist_set(value):
    return {
        normalize(a)
        for a in re.split(r"[;,]", value or "")
        if normalize(a)
    }


def rejection_reason(source, candidate,
                     remixes=True,
                     instrumentals=False,
                     live=False):

    title = normalize(candidate["title"])
    artists = normalize(candidate["artists"])

    blocked = (
        r"\b(karaoke|tribute|soundalike|"
        r"sound alike|originally performed by|"
        r"made famous by|in the style of|"
        r"cover version|sped up|slowed|nightcore)\b"
    )

    if re.search(blocked, title + " " + artists):
        return "unwanted_recording"

    if base_title(source["title"]) == base_title(candidate["title"]):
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
