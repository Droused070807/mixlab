import math
from collections import Counter

FEATURE_WEIGHTS = {
    "energy": 0.30,
    "danceability": 0.25,
    "valence": 0.15,
    "speechiness": 0.15,
    "acousticness": 0.10,
    "instrumentalness": 0.05,
}


def valid(value):
    try:
        value = float(value)
        return math.isfinite(value) and 0 <= value <= 1
    except (TypeError, ValueError):
        return False


def artist_affinity(candidate_artists, artist_counts):
    if not artist_counts:
        return None

    maximum = max(artist_counts.values())

    if maximum <= 0:
        return None

    count = max(
        (artist_counts.get(a, 0) for a in candidate_artists),
        default=0
    )

    if count <= 0:
        return 0.0

    return round(
        100 * math.log1p(count) / math.log1p(maximum),
        2
    )


def build_profile(tracks):
    profile = {}
    coverage = {}

    for feature in FEATURE_WEIGHTS:
        values = [
            float(t[feature])
            for t in tracks
            if valid(t.get(feature))
        ]

        coverage[feature] = len(values)

        if len(values) >= 5:
            profile[feature] = sum(values) / len(values)

    return {
        "features": profile,
        "coverage": coverage,
        "trackCount": len(tracks)
    }


def taste_similarity(profile, candidate):
    distance = 0.0
    available = 0.0

    for feature, weight in FEATURE_WEIGHTS.items():
        a = profile.get("features", {}).get(feature)
        b = candidate.get(feature)

        if not valid(a) or not valid(b):
            continue

        distance += weight * abs(float(a) - float(b))
        available += weight

    if available < 0.50:
        return None

    return round(
        100 * math.exp(-2.5 * distance / available),
        2
    )


def personal_score(affinity, taste):
    components = []

    if affinity is not None:
        components.append((affinity, 0.60))

    if taste is not None:
        components.append((taste, 0.40))

    if not components:
        return None

    return round(
        sum(v * w for v, w in components)
        / sum(w for _, w in components),
        2
    )


def personalized_rank(base_rank, taste_score, strength=0.25):
    strength = float(strength)

    if not math.isfinite(strength) or not 0 <= strength <= 0.60:
        raise ValueError("Invalid personalization strength")

    if taste_score is None or strength == 0:
        return base_rank

    return round(
        (1 - strength) * base_rank +
        strength * taste_score,
        3
    )


def candidate_personalization(
    candidate,
    candidate_artists,
    profile
):
    affinity = artist_affinity(
        candidate_artists,
        profile.get("artistCounts", {})
    )

    taste = taste_similarity(
        profile.get("audioProfile", {}),
        candidate
    )

    return {
        "artistAffinity": affinity,
        "tasteSimilarity": taste,
        "personalScore": personal_score(affinity, taste)
    }


def protected_personalized_rank(
    base_rank,
    taste_score,
    compatibility,
    strength=0.25
):
    strength = float(strength)

    if not math.isfinite(strength) or not 0 <= strength <= 0.60:
        raise ValueError("Invalid personalization strength")

    if taste_score is None or strength == 0:
        return base_rank

    compatibility = float(compatibility)

    if not math.isfinite(compatibility) or not 0 <= compatibility <= 100:
        raise ValueError("Invalid compatibility")

    # Personalization cannot boost low-quality mixes.
    quality_factor = max(
        0.0,
        min(1.0, (compatibility - 80) / 15)
    )

    effective_strength = strength * quality_factor

    adjusted = personalized_rank(
        base_rank,
        taste_score,
        effective_strength
    )

    return round(adjusted, 3)


def compatibility_first_rank(
    base_rank,
    taste_score,
    compatibility,
    strength=0.25
):
    strength = float(strength)

    if not math.isfinite(strength) or not 0 <= strength <= 0.60:
        raise ValueError("Invalid personalization strength")

    if taste_score is None or strength == 0:
        return base_rank

    compatibility = float(compatibility)
    taste_score = float(taste_score)

    if not math.isfinite(compatibility) or not 0 <= compatibility <= 100:
        raise ValueError("Invalid compatibility")

    if not math.isfinite(taste_score) or not 0 <= taste_score <= 100:
        raise ValueError("Invalid taste score")

    if compatibility <= 90:
        return base_rank

    # Unfamiliar songs are never penalized.
    affinity_factor = max(
        0.0,
        (taste_score - 50) / 50
    )

    # Reward only excellent compatible mixes.
    quality_factor = min(
        1.0,
        (compatibility - 90) / 5
    )

    # Maximum bonus: six ranking points.
    bonus = (
        10
        * strength
        * affinity_factor
        * quality_factor
    )

    return round(
        min(100.0, base_rank + bonus),
        3
    )
