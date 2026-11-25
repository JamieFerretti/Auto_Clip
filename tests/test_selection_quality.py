from types import SimpleNamespace
from unittest.mock import Mock
import json

import pytest

from auto_clip.models import CandidateBatch, SelectionOptions, Segment, Transcript, Word
from auto_clip.services.highlights import HighlightService, PROMPT_VERSION, selection_prompt, transcript_chunks
from auto_clip.services.selection import select_candidates, score_candidate, speech_stats
from auto_clip.database import Repository
from auto_clip.pipeline import Pipeline


def test_shorter_clips_require_explicit_opt_in_and_default_is_20_60():
    assert SelectionOptions().min_duration == 20 and SelectionOptions().max_duration == 60
    with pytest.raises(ValueError, match="explicit"):
        SelectionOptions(min_duration=7)
    assert SelectionOptions(min_duration=7, allow_short_clips=True).min_duration == 7
    with pytest.raises(ValueError):
        SelectionOptions(modes=["custom"])


@pytest.mark.parametrize("duration", [5.94, 6.02, 6.26, 6.42, 7.64, 10.4, 14.2, 19.999, 60.001])
def test_real_world_short_durations_cannot_pass_default_policy(transcript, candidate, duration):
    accepted, rejected = select_candidates([candidate.model_copy(update={"end": duration})], transcript, SelectionOptions())
    assert accepted == [] and rejected[0]["reason"] == "duration_or_source_bounds"


def test_seven_second_core_can_be_rejected_while_full_context_is_accepted(transcript, candidate):
    core = candidate.model_copy(update={"end": 7})
    full = candidate.model_copy(update={"end": 25})
    result, rejected = select_candidates([core, full], transcript, SelectionOptions())
    assert len(result) == 1 and result[0].duration == 25
    assert rejected[0]["reason"] == "duration_or_source_bounds"


def test_short_opt_in_still_enforces_configured_minimum_and_sentence_boundaries(transcript, candidate):
    options = SelectionOptions(min_duration=5, max_duration=10, allow_short_clips=True)
    result, _ = select_candidates([candidate.model_copy(update={"end": 7})], transcript, options)
    assert result[0].end == 10  # Finish the sentence; do not cut it at 7 seconds.
    result, reasons = select_candidates([candidate.model_copy(update={"end": 4})], transcript, options)
    assert not result and reasons[0]["reason"] == "duration_or_source_bounds"


@pytest.mark.parametrize("update,reason", [
    ({"complete_context": False}, "incomplete_setup_or_payoff"),
    ({"complete_payoff": False}, "incomplete_setup_or_payoff"),
    ({"dialogue_source": "game"}, "suspected_game_or_cutscene_only"),
    ({"cutscene_probability": 0.9}, "suspected_game_or_cutscene_only"),
    ({"start": 40, "end": 41}, "invalid_central_moment"),
])
def test_incomplete_or_cinematic_candidates_rejected(transcript, candidate, update, reason):
    clip = candidate.model_copy(update={"moment": candidate.moment.model_copy(update=update)})
    result, reasons = select_candidates([clip], transcript, SelectionOptions())
    assert not result and reasons[0]["reason"] == reason


def test_uncertainty_is_visible_and_penalized_not_invented(transcript, candidate):
    uncertain = candidate.model_copy(update={"moment": candidate.moment.model_copy(update={"dialogue_source": "uncertain", "cutscene_probability": 0.1})})
    result, _ = select_candidates([uncertain], transcript, SelectionOptions())
    certain, _ = select_candidates([candidate], transcript, SelectionOptions())
    assert result and result[0].warnings and result[0].score < certain[0].score


def test_scores_are_computed_locally_and_weak_payoff_is_penalized(transcript, candidate):
    inflated = candidate.model_copy(update={"score": 100, "scores": candidate.scores.model_copy(update={"humour": 0, "entertainment": 0, "streamer_reaction": 0, "payoff": 0})})
    result, reasons = select_candidates([inflated], transcript, SelectionOptions())
    assert not result and reasons[0]["reason"] == "below_quality_or_confidence_threshold"
    stats = speech_stats(transcript, 0, 25)
    assert score_candidate(inflated, SelectionOptions(modes=["funny_moments"]), stats) < 50


def test_boundary_expansion_cannot_exceed_maximum(transcript, candidate):
    clip = candidate.model_copy(update={"end": 59})
    assert select_candidates([clip], transcript, SelectionOptions(max_duration=59))[1][0]["reason"] == "sentence_boundary_or_duration_conflict"


def test_silence_is_rejected_not_used_as_duration_padding(candidate):
    transcript = Transcript(source_hash="test", model="small", language="en", duration=60,
        segments=[Segment(start=0, end=2, text="One remark.", words=[Word(start=0, end=2, text="One remark.")]),
                  Segment(start=24, end=25, text="End.", words=[Word(start=24, end=25, text="End.")])])
    result, rejected = select_candidates([candidate], transcript, SelectionOptions())
    assert not result and rejected[0]["reason"] == "excessive_silence"


def test_zero_suggestions_is_successful_and_cached_without_repeat_charges(settings, transcript):
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[]))
    service = HighlightService(settings, client)
    assert service.detect(transcript, SelectionOptions(), allow_api=True) == []
    assert service.last_report["accepted_count"] == 0
    assert service.detect(transcript, SelectionOptions(), allow_api=False) == []
    assert client.responses.parse.call_count == 1


def test_cache_revalidates_bad_duration_and_does_not_return_stale_short_clip(settings, transcript, candidate):
    service = HighlightService(settings, Mock())
    plan = service.plan(transcript, SelectionOptions())
    plan["path"].write_text(CandidateBatch(clips=[candidate.model_copy(update={"end": 7})]).model_dump_json(), encoding="utf-8")
    assert service.detect(transcript, SelectionOptions(), allow_api=False) == []
    assert service.last_report["rejected"][0]["reason"] == "duration_or_source_bounds"


def test_prompt_prioritizes_streamer_moments_and_custom_preferences_change_cache(settings, transcript):
    base = SelectionOptions()
    prompt = selection_prompt(base, 8)
    assert "ZERO" in prompt and "NPC dialogue" in prompt and "TWO STEPS" in prompt and "CANNOT reliably" in prompt
    customized = SelectionOptions(custom_instructions="Prioritize failed escapes and sarcastic reactions")
    service = HighlightService(settings)
    assert service.plan(transcript, base)["path"] != service.plan(transcript, customized)["path"]
    assert "user_preferences" in json.loads(service.plan(transcript, customized)["requests"][0]["text"])
    chunks = transcript_chunks(transcript, 1000, 100)
    assert len(chunks) < 10  # Large requested context cannot create near-identical request loops.


def test_repository_rejects_invalid_ai_duration_and_persists_policy(settings, candidate):
    repo = Repository(settings.data_dir / "test.sqlite3")
    repo.add_source(id="s", source_url=None, video_id=None, title="Test", channel="Creator", local_path="test.mp4", duration=180)
    with pytest.raises(ValueError, match="duration policy"):
        repo.save_candidates("s", [candidate.model_copy(update={"end": 7})], SelectionOptions(), PROMPT_VERSION)
    assert repo.clips() == []
    repo.save_candidates("s", [candidate], SelectionOptions(), PROMPT_VERSION)
    clip = repo.clips()[0]
    assert clip["origin"] == "ai" and json.loads(clip["selection_options"])["min_duration"] == 20
    repo.add_feedback(clip["id"], "Not funny", "Local note, not a model instruction")
    repo.add_feedback(clip["id"], "Missing context")
    assert repo.feedback_summary(["funny_moments"], "Creator")["same_creator"] == {"Missing context": 1}
    assert repo.feedback_for_clips([clip["id"]]) == {clip["id"]: "Missing context"}


def test_render_guard_rejects_a_corrupted_persisted_ai_interval(settings, candidate):
    pipeline = Pipeline(settings)
    repo = pipeline.repository
    repo.add_source(id="s", source_url=None, video_id=None, title="Test", channel=None, local_path="test.mp4", duration=180)
    repo.save_candidates("s", [candidate], SelectionOptions(), PROMPT_VERSION)
    clip = repo.clips()[0]
    repo.decide(clip["id"], "selected")
    with repo.connect() as db:
        db.execute("UPDATE clips SET end=7 WHERE id=?", (clip["id"],))
    with pytest.raises(ValueError, match="duration policy"):
        pipeline.render_clip(clip["id"])


def test_model_comparison_cannot_reuse_another_models_custom_price(settings):
    from decimal import Decimal
    from auto_clip.services.api_budget import settings_for_model, pricing, CostProtectionError
    settings.api_input_usd_per_million = Decimal("0.01")
    settings.api_output_usd_per_million = Decimal("0.01")
    different = settings_for_model(settings, "gpt-4.1-mini")
    assert pricing(different) == (Decimal("0.40"), Decimal("0.10"), Decimal("1.60"))
    assert different.data_dir == settings.data_dir
    with pytest.raises(CostProtectionError, match="Unknown model pricing"):
        pricing(settings_for_model(settings, "unknown-expensive-model"))


def test_snapshot_report_retains_scores_even_if_a_clip_is_reassessed(settings, transcript, candidate):
    service = HighlightService(settings, Mock())
    service.client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate]))
    result = service.detect(transcript, SelectionOptions(), allow_api=True)
    report = service.last_report
    assert report["accepted"][0]["duration"] >= 20
    assert report["accepted"][0]["scores"]["humour"] == 90
    assert report["request_ids"] and report["api_cost_nano"] > 0
    repo = Repository(settings.data_dir / "test.sqlite3")
    repo.add_source(id="s", source_url=None, video_id=None, title="Test", channel="Creator", local_path="test.mp4", duration=180)
    repo.save_candidates("s", result, SelectionOptions(), PROMPT_VERSION)
    repo.record_analysis("s", report, [repo.clips()[0]["id"]])
    assert repo.analysis_runs("s")[0]["report"]["accepted"][0]["scores"]["humour"] == 90


def test_rejection_reasons_survive_complete_analysis_cache(settings, transcript, candidate):
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate.model_copy(update={"end": 7})]))
    service = HighlightService(settings, client)
    assert service.detect(transcript, SelectionOptions(), allow_api=True) == []
    reasons = service.last_report["rejected"]
    assert any(reason["reason"] == "duration_or_source_bounds" for reason in reasons)
    assert service.detect(transcript, SelectionOptions(), allow_api=False) == []
    assert service.last_report["rejected"] == reasons and service.last_report["api_cost_nano"] == 0
    assert client.responses.parse.call_count == 1


def test_schema_upgrade_keeps_legacy_short_clips_and_saved_settings(settings, candidate):
    path = settings.data_dir / "legacy.sqlite3"
    repo = Repository(path)
    repo.add_source(id="s", source_url=None, video_id=None, title="Legacy", channel=None, local_path="legacy.mp4", duration=180)
    repo.save_candidates("s", [candidate.model_copy(update={"end": 7})])
    clip = repo.clips()[0]
    repo.decide(clip["id"], "selected")
    repo.render_status(clip["id"], "rendered", "existing-render.mp4", "existing-key")
    original_settings = repo.editor_settings(clip["id"])
    with repo.connect() as db:
        for column in ("origin", "selection_options", "prompt_version"):
            db.execute(f"ALTER TABLE clips DROP COLUMN {column}")
    upgraded = Repository(path)
    preserved = upgraded.clip(clip["id"])
    assert preserved["end"]-preserved["start"] == 7
    assert preserved["origin"] == "legacy" and preserved["approval"] == "selected"
    assert preserved["output_path"] == "existing-render.mp4"
    assert upgraded.editor_settings(clip["id"]) == original_settings
