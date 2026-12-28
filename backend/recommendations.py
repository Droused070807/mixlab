"""One response contract, separate score bases and explicit audio feasibility."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict

from backend import audio_api
from backend.mix_score import playlist_rank, valid_bpm, valid_key
from backend.recording_identity import RecordingIndex

router = APIRouter(prefix="/api", tags=["recommendations"])
VERSION = "1.0"


class TrackInput(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=1000)
    title: str | None = Field(default=None, max_length=500)
    artists: str | None = Field(default=None, max_length=1000)
    spotifyId: str | None = Field(default=None, max_length=128)
    catalogId: str | None = Field(default=None, max_length=128)
    audioId: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    isrc: str | None = Field(default=None, max_length=32)
    duration: float | None = Field(default=None, ge=0, le=86400)
    bpm: float | None = None
    key: str | None = Field(default=None, max_length=16)
    energy: float | None = None
    danceability: float | None = None
    cover: str | None = Field(default=None, max_length=2048)
    url: str | None = Field(default=None, max_length=2048)
    source: str | None = Field(default=None, max_length=500)


class ProfileTrack(BaseModel):
    spotifyId: str = Field(min_length=1, max_length=128)
    catalogId: str | None = Field(default=None, max_length=128)
    name: str = Field(default="", max_length=1000)
    artists: str = Field(default="", max_length=1000)


class CatalogRequest(BaseModel):
    scope: Literal["catalog"]
    id: str = Field(min_length=1, max_length=128)
    seed: TrackInput | None = None
    limit: int = Field(default=30, ge=1, le=50)
    tolerance: float = Field(default=6, ge=1, le=15)
    ranking: Literal["balanced","familiar","harmonic"] = "balanced"
    style: Literal["legacy","similar","strict","cross"] = "legacy"
    energy: Literal["maintain","up","down"] = "maintain"
    diversity: bool = True
    remixes: bool = True
    instrumentals: bool = False
    live: bool = False
    familiar: str = Field(default="", max_length=8000)
    strength: float = Field(default=0, ge=0, le=.60)
    tracks: list[ProfileTrack] = Field(default_factory=list, max_length=1000)


class PlaylistRequest(BaseModel):
    scope: Literal["playlist"]
    seed: TrackInput
    tracks: list[TrackInput] = Field(max_length=1000)
    tolerance: float = Field(default=6, ge=1, le=15)
    limit: int = Field(default=30, ge=1, le=30)


class AudioRequest(BaseModel):
    scope: Literal["audio"]
    audioId: str = Field(pattern=r"^[a-f0-9]{64}$")
    mode: Literal["classic","hybrid","two_stage","personal"] = "classic"
    votes: dict[str, Literal["like","avoid","neutral"]] = Field(default_factory=dict, max_length=10000)


RecommendationRequest = Annotated[CatalogRequest | PlaylistRequest | AudioRequest, Field(discriminator="scope")]


class TransitionAssessment(BaseModel):
    status: Literal["not_evaluated","metadata_only","review_required","plan_available","incompatible","unavailable"]
    rendered: Literal[False] = False
    audioId: str | None = None


class Assessment(BaseModel):
    engine: str
    requestedEngine: str
    scoreBasis: Literal["metadata_heuristic","audio_heuristic"]
    compatibilityScore: float | None = None
    rankScore: float | None = None
    discoveryScore: float | None = None
    components: dict[str, float] = Field(default_factory=dict)
    missingComponents: list[str] = Field(default_factory=list)
    preferenceScope: Literal["none","symmetric_audio_pair","directional_playlist"] = "none"
    eligible: bool
    fallback: bool = False
    experimental: bool = False
    reasonCodes: list[str] = Field(default_factory=list)
    transition: TransitionAssessment


def metadata_transition(seed, target):
    if seed["status"] in ("candidate", "ambiguous") or target["status"] in ("candidate", "ambiguous"):
        return TransitionAssessment(status="review_required")
    if seed["status"] != "linked" or target["status"] != "linked":
        return TransitionAssessment(status="metadata_only")
    try:
        audio_api.prepare_pair(seed["audioId"], target["audioId"])
    except HTTPException as exc:
        status = "incompatible" if exc.status_code == 422 else "unavailable"
        return TransitionAssessment(status=status, audioId=target["audioId"])
    return TransitionAssessment(status="plan_available", audioId=target["audioId"])


def identity_input(row):
    title, _, credits = (row.get("name") or "").partition(" — ")
    return {**row, "title":row.get("title") or title,
            "artists":row.get("artists") or row.get("artist") or credits}


def metadata_rows(source, rows, engine, requested=None):
    try:
        index = RecordingIndex(audio_api.library()["tracks"])
    except (OSError, ValueError, KeyError, TypeError):
        index = None
    seed = index.resolve(identity_input(source)) if index else None
    result = []
    for row in rows:
        target = index.resolve(identity_input(row)) if index else None
        transition = metadata_transition(seed,target) if seed and target else TransitionAssessment(status="not_evaluated")
        a = Assessment(engine=engine, requestedEngine=requested or engine, fallback=bool(requested and requested!=engine), scoreBasis="metadata_heuristic",
                       compatibilityScore=row["score"], rankScore=row.get("rankScore",row["score"]),
                       discoveryScore=row.get("styleScore"), components=row.get("metadataComponents",{}),
                       missingComponents=row.get("missingComponents",[]), eligible=True,
                       transition=transition)
        result.append({**row, "audioResolution":target, "assessment":a.model_dump()})
    return result


def audio_rows(rows, mode):
    results = []
    for row in rows:
        engine = row.get("engine") or "not_scored"
        reasons = []
        if row.get("vote") == "avoid":
            reasons.append("symmetric_avoid")
        if row.get("planStatus") == "incompatible":
            reasons.append("plan_rejected")
        elif row.get("planStatus") == "unavailable":
            reasons.append("analysis_unavailable")
        elif row.get("shortlisted") is False:
            reasons.append("outside_shortlist")
        elif "score" not in row:
            reasons.append("audio_features_unavailable")
        elif not row["eligible"] and row.get("vote") != "avoid":
            reasons.append("below_threshold")
        a = Assessment(engine=engine, requestedEngine=mode, scoreBasis="audio_heuristic",
                       compatibilityScore=row.get("compatibilityScore"),rankScore=row.get("score"),
                       discoveryScore=row.get("discovery"),components=row.get("scores",{}),
                       preferenceScope="symmetric_audio_pair", eligible=row["eligible"],
                       fallback=engine not in (mode,"not_scored"), experimental=engine=="personal",
                       reasonCodes=reasons,
                       transition=TransitionAssessment(status=row.get("planStatus","not_evaluated"),audioId=row["audioId"]))
        results.append({**row,"assessment":a.model_dump()})
    return results


class RecommendationRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    assessment: Assessment


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    contractVersion: Literal["1.0"]
    scope: Literal["catalog","playlist","audio"]
    source: dict
    recommendations: list[RecommendationRow]


@router.post("/recommendations", response_model=RecommendationResponse)
def recommendations(body: RecommendationRequest):
    # Import inside the handler to avoid a circular dependency with main's routers.
    from backend import main
    if body.scope == "audio":
        rows = audio_api.matches(body.audioId, body.votes, body.mode)
        return {"contractVersion":VERSION,"scope":"audio","source":{"audioId":body.audioId},
                "recommendations":audio_rows(rows,body.mode)}
    if body.scope == "playlist":
        source = body.seed.model_dump(exclude_none=True)
        if not valid_bpm(source.get("bpm")) or not valid_key(source.get("key")):
            raise HTTPException(422,"Seed needs valid BPM and musical key")
        rows = playlist_rank(source,[t.model_dump(exclude_none=True) for t in body.tracks],body.tolerance,body.limit)
        return {"contractVersion":VERSION,"scope":"playlist","source":source,
                "recommendations":metadata_rows(source,rows,"playlist_metadata")}
    if body.seed and (body.seed.catalogId or body.seed.spotifyId) != body.id:
        raise HTTPException(422,"Seed identity does not match catalog request")
    params = body.model_dump(exclude={"scope","seed","strength","tracks"})
    if body.strength>0 and body.ranking!="harmonic":
        profile=main.PersonalizedRecommendationRequest(**params,strength=body.strength,
                    tracks=[t.model_dump() for t in body.tracks])
        data=main.personalized_recommend(profile)
        requested="catalog_personalized"
        engine=requested if data["personalization"]["applied"] else "catalog_metadata"
    else:
        data=main._recommend(**params)
        engine=requested="catalog_metadata"
    source=body.seed.model_dump(exclude_none=True) if body.seed else data["source"]
    return {**data,"contractVersion":VERSION,"scope":"catalog",
            "recommendations":metadata_rows(source,data["recommendations"],engine,requested)}
