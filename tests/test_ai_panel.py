from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.models import CandidateBatch, SelectionOptions
from auto_clip.pipeline import Pipeline
from auto_clip.services.highlights import HighlightService
from auto_clip.services.ingestion import IngestionService
from auto_clip.services.transcription import TranscriptionService
from auto_clip.ui.ai_clips import AnalysisJob, analysis_error
from test_clip_editor import widget, open_create, navigate
from test_framing import quadrant_video
from test_video_integration import media_settings


def finish_job(app):
    if "analysis_job" in app.session_state:
        app.session_state["analysis_job"].future.result(timeout=20)
    app.run()


def test_ai_ui_requires_consent_and_generates_renders_and_caches(media_settings, quadrant_video, candidate, monkeypatch):
    media_settings.openai_api_key = "test-not-a-real-key"
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    # Existing manual clips must not be auto-rendered by this AI run.
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 0.5, "title": "Manual"})])
    manual = pipeline.repository.clips()[0]

    class SpeechModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, *args, **kwargs):
            return iter([SimpleNamespace(start=0, end=2, text="Useful story",
                words=[SimpleNamespace(start=0, end=1, word="Useful"), SimpleNamespace(start=1, end=2, word="story")])]), SimpleNamespace(language="en")

    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[
        candidate.model_copy(update={"start": 0, "end": 1.5, "title": "AI selected story"})]))
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    monkeypatch.setattr("auto_clip.pipeline.TranscriptionService", lambda s: TranscriptionService(s, SpeechModel))
    monkeypatch.setattr("auto_clip.pipeline.HighlightService", lambda s: HighlightService(s, client))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_create(app)
    assert not app.exception and not app.error
    assert widget(app.button, "Generate Highlights").disabled
    widget(app.checkbox, "Allow shorter clips (under 20 seconds)").check().run()
    widget(app.number_input, "Minimum clip length (seconds)").set_value(1).run()
    widget(app.number_input, "Maximum clip length (seconds)").set_value(2).run()
    widget(app.checkbox, "I authorize paid OpenAI API requests for this analysis").check().run()
    widget(app.checkbox, "I confirm this multi-request or expensive batch within the daily limit").check().run()
    widget(app.checkbox, "Also render suggested clips automatically").check().run()
    client.responses.parse.assert_not_called()
    widget(app.button, "Generate Highlights").click().run()
    finish_job(app)
    assert not app.exception and not app.error
    assert client.responses.parse.call_count == 1
    result = app.session_state["ai_result"]
    assert len(result["clip_ids"]) == len(result["rendered"]) == 1
    assert result["failures"] == [] and Path(result["rendered"][0]).is_file()
    assert app.session_state["workspace"] == "Discover"
    assert app.session_state["active_clip"] == result["clip_ids"][0]
    assert pipeline.repository.clip(manual["id"])["render_status"] == "pending"
    assert pipeline.repository.clip(result["clip_ids"][0])["render_status"] == "rendered"
    open_create(app)
    assert not widget(app.checkbox, "I authorize paid OpenAI API requests for this analysis").value
    widget(app.button, "Use cached AI analysis only").click().run()
    finish_job(app)
    assert not app.exception and not app.error
    assert client.responses.parse.call_count == 1


def test_missing_key_and_invalid_duration_block_paid_generation(media_settings, quadrant_video, monkeypatch):
    pipeline = Pipeline(media_settings)
    IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    media_settings.openai_api_key = ""
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_create(app)
    widget(app.checkbox, "I authorize paid OpenAI API requests for this analysis").check().run()
    assert widget(app.button, "Generate Highlights").disabled
    widget(app.number_input, "Minimum clip length (seconds)").set_value(70).run()
    assert widget(app.button, "Use cached AI analysis only").disabled
    assert not app.exception


def test_auto_render_respects_rejections_and_preserves_other_results():
    pipeline = Mock()
    pipeline.analyze.return_value = [{"id": "rejected"}, {"id": "failed"}, {"id": "ok"}]
    pipeline.repository.clip.side_effect = lambda clip_id: {"approval": "rejected" if clip_id == "rejected" else "generated"}
    pipeline.render_clip.side_effect = [ValueError("No audio"), Path("ok.mp4")]
    job = AnalysisJob(pipeline, "source", SelectionOptions(), allow_api=True, render_clips=True)
    result = job.future.result(timeout=5)
    assert result["skipped"] == ["rejected"]
    assert result["failures"][0]["clip_id"] == "failed"
    assert result["rendered"] == ["ok.mp4"]
    assert pipeline.repository.decide.call_count == 2


def test_sdk_errors_do_not_expose_credentials():
    error_type = type("AuthenticationError", (Exception,), {})
    assert "secret-value" not in analysis_error(error_type("secret-value"))
    assert "secret-value" not in analysis_error(RuntimeError("secret-value"))
    assert "API key" in analysis_error(error_type("secret-value"))


def test_dashboard_shows_spending_and_exhausted_budget_blocks_api(media_settings, quadrant_video, monkeypatch):
    from auto_clip.services.api_budget import UsageLedger, nano, pricing
    media_settings.openai_api_key = "test-not-a-real-key"
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    ledger = UsageLedger(media_settings)
    request_id, _ = ledger.reserve("older-request", source["id"], nano("0.50"), pricing(media_settings))
    ledger.finish(request_id, "uncertain")
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_create(app)
    assert not app.exception and not app.error
    navigate(app, "Settings")
    widget(app.radio, "Settings section").set_value("API usage and spending").run()
    values = {metric.label: metric.value for metric in app.metric}
    assert values["Today estimated (USD)"] == "$0.5000"
    assert values["Daily limit (USD)"] == "$0.50"
    assert values["Available (USD)"] == "$0.0000"
    assert len(app.dataframe) == 3
    open_create(app)
    widget(app.checkbox, "I authorize paid OpenAI API requests for this analysis").check().run()
    widget(app.checkbox, "I confirm this multi-request or expensive batch within the daily limit").check().run()
    assert widget(app.button, "Generate Highlights").disabled
    assert not widget(app.button, "Use cached AI analysis only").disabled
