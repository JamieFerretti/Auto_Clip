import pytest

from auto_clip.config import Settings
from auto_clip.models import Candidate, Segment, Transcript, Word, SelectionScores, MomentEvidence


@pytest.fixture
def settings(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", input_dir=tmp_path / "input_videos", min_free_gb=0)
    settings.prepare()
    return settings


@pytest.fixture
def transcript():
    return Transcript(source_hash="abc", model="small", language="en", duration=180,
        segments=[Segment(start=i, end=i+5, text=f"Actual speech {i}",
            words=[Word(start=i, end=i+2, text="Actual"), Word(start=i+2, end=i+5, text=f"speech {i}.")])
            for i in range(0, 180, 5)])


@pytest.fixture
def candidate():
    return Candidate(start=0, end=25, title="An idea", description="A useful idea", hashtags=["#ideas"],
                     hook="Listen", score=90, reason="A complete thought", excerpt="Model excerpt",
                     scores=SelectionScores(**{key: 90 for key in SelectionScores.model_fields}),
                     moment=MomentEvidence(start=0.6, end=0.9, description="An unexpected funny remark",
                         setup="The speaker sets up a story", payoff="The story has a twist", reaction="They laugh",
                         complete_context=True, complete_payoff=True, dialogue_source="streamer",
                         attribution_reason="Explicit streamer self-reference in test fixture", cutscene_probability=0))
