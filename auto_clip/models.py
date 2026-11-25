import math
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Word(StrictModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str

    @model_validator(mode="after")
    def ordered(self):
        if self.end < self.start:
            raise ValueError("Word ends before it starts")
        return self


class Segment(Word):
    words: list[Word] = Field(default_factory=list)


class Transcript(StrictModel):
    source_hash: str
    model: str
    language: str
    duration: float = Field(gt=0)
    segments: list[Segment]

    @model_validator(mode="after")
    def timestamps(self):
        previous = 0.0
        for segment in self.segments:
            if segment.start < previous or segment.end > self.duration + 0.5:
                raise ValueError("Transcript timestamps are outside the source or unordered")
            previous = segment.start
            for word in segment.words:
                if word.start < segment.start - 0.5 or word.end > segment.end + 0.5:
                    raise ValueError("Word timestamp is outside its segment")
        return self


CLIPPING_MODES = {
    "funny_moments": "Funny moments", "streamer_reactions": "Streamer reactions",
    "gaming_highlights": "Gaming highlights", "storytelling": "Storytelling",
    "controversial_opinions": "Controversial opinions", "educational": "Educational content",
    "general": "General highlights", "custom": "Custom instructions",
}
ClipMode = Literal["funny_moments", "streamer_reactions", "gaming_highlights", "storytelling",
                   "controversial_opinions", "educational", "general", "custom"]
FeedbackLabel = Literal["Good clip", "Bad clip", "Not funny", "Missing context", "Cutscene or gameplay only",
                        "Bad timestamps", "Too short", "Too long"]


class SelectionScores(StrictModel):
    humour: int = Field(ge=0, le=100)
    entertainment: int = Field(ge=0, le=100)
    streamer_reaction: int = Field(ge=0, le=100)
    opening_hook: int = Field(ge=0, le=100)
    standalone_context: int = Field(ge=0, le=100)
    payoff: int = Field(ge=0, le=100)
    pacing: int = Field(ge=0, le=100)
    confidence: int = Field(ge=0, le=100)


class MomentEvidence(StrictModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    description: str
    setup: str
    payoff: str
    reaction: str
    complete_context: bool
    complete_payoff: bool
    dialogue_source: Literal["streamer", "mixed", "game", "uncertain"]
    attribution_reason: str
    cutscene_probability: float = Field(ge=0, le=1)


class Candidate(StrictModel):
    start: float
    end: float
    title: str
    description: str
    hashtags: list[str]
    hook: str
    score: int = Field(ge=0, le=100)
    reason: str
    excerpt: str
    scores: SelectionScores | None = None
    moment: MomentEvidence | None = None
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def ordered(self):
        if not (math.isfinite(self.start) and self.start >= 0 and self.end > self.start):
            raise ValueError("Invalid clip interval")
        return self

    @property
    def duration(self):
        return self.end - self.start


class CandidateBatch(StrictModel):
    clips: list[Candidate]


class SelectionOptions(StrictModel):
    count: int = Field(default=8, ge=1, le=15)
    min_duration: float = Field(default=20, gt=0)
    max_duration: float = Field(default=60, gt=0, le=180)
    allow_short_clips: bool = False
    modes: list[ClipMode] = Field(default_factory=lambda: ["funny_moments", "streamer_reactions"], min_length=1, max_length=8)
    custom_instructions: str = Field(default="", max_length=4000)
    context_before: float = Field(default=8, ge=0, le=30)
    context_after: float = Field(default=5, ge=0, le=30)
    min_quality_score: int = Field(default=65, ge=0, le=100)
    min_confidence: int = Field(default=60, ge=0, le=100)
    use_audio_analysis: bool = False

    @model_validator(mode="after")
    def duration_range(self):
        if self.max_duration < self.min_duration:
            raise ValueError("Maximum duration must be at least minimum duration")
        if self.min_duration < 20 and not self.allow_short_clips:
            raise ValueError("Clips shorter than 20 seconds require the explicit Allow shorter clips option")
        if "custom" in self.modes and not self.custom_instructions.strip():
            raise ValueError("Enter custom instructions when Custom instructions mode is selected")
        self.modes = sorted(set(self.modes))
        return self
