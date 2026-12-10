import math

STYLE_WEIGHTS = {
    "danceability": 0.25,
    "valence": 0.20,
    "speechiness": 0.30,
    "acousticness": 0.15,
    "instrumentalness": 0.05,
    "loudness": 0.03,
    "liveness": 0.02,
}

def normalize(feature, value):
    if value is None:
        return None

    try:
        value = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(value):
        return None

    if feature == "loudness":
        return max(0, min(1, (value + 35) / 35))

    if not 0 <= value <= 1:
        return None

    return value


def style_similarity(source, target):
    distance = 0.0
    available_weight = 0.0
    differences = {}

    for feature, weight in STYLE_WEIGHTS.items():
        a = normalize(feature, source.get(feature))
        b = normalize(feature, target.get(feature))

        if a is None or b is None:
            continue

        difference = abs(a - b)

        if feature == "speechiness":
            difference = min(1, difference * 3)

        differences[feature] = round(difference, 4)
        distance += weight * difference
        available_weight += weight

    if available_weight < 0.70:
        return {
            "score": None,
            "coverage": round(available_weight, 3),
            "differences": differences
        }

    distance /= available_weight

    score = 100 * math.exp(-2.5 * distance)

    return {
        "score": round(score, 2),
        "coverage": round(available_weight, 3),
        "differences": differences
    }


def style_rank(
    compatibility,
    style,
    relevance,
    progression,
    mode="similar",
    directional=False
):
    style_weight = {
        "strict": 0.40,
        "similar": 0.30,
        "cross": 0.05,
    }[mode]

    energy_weight = 0.25 if directional else 0.15
    relevance_weight = 0.10

    if style is None:
        style_weight = 0

    compatibility_weight = (
        1 - style_weight
        - energy_weight
        - relevance_weight
    )

    return (
        compatibility_weight * compatibility
        + style_weight * (style or 0)
        + energy_weight * progression
        + relevance_weight * relevance
    )
