import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.pipeline import Pipeline
from auto_clip.framing import EditorSettings
from auto_clip.services.ingestion import IngestionService
from test_clip_editor import widget, navigate
from test_framing import quadrant_video
from test_video_integration import media_settings


def test_trim_metadata_and_approval_are_atomic_and_distinct(settings, candidate, tmp_path):
    repo = Pipeline(settings).repository
    repo.add_source(id="s", source_url=None, video_id=None, title="Footage", channel=None, local_path="source.mp4", duration=180)
    repo.save_candidates("s", [candidate, candidate.model_copy(update={"start": 30, "end": 55})])
    clip = repo.clips()[0]
    output = tmp_path / "rendered.mp4"
    output.write_bytes(b"existing render")
    args = dict(editor=EditorSettings(), start=clip["start"], end=clip["end"], title="My title", description="My description", hashtags=["#gaming"])
    with pytest.raises(ValueError, match="Keep and render"):
        repo.approve_publishing(clip["id"])
    repo.decide(clip["id"], "selected")
    repo.render_status(clip["id"], "rendered", str(output), "render-key")
    repo.approve_publishing(clip["id"])
    assert repo.publishing_approved(clip["id"])
    repo.save_clip_edits(clip["id"], **args)
    assert not repo.publishing_approved(clip["id"])
    assert repo.clip(clip["id"])["render_status"] == "rendered"  # Metadata doesn't re-encode.
    repo.approve_publishing(clip["id"])
    with pytest.raises(ValueError, match="exact interval"):
        repo.save_clip_edits(clip["id"], **{**args, "start": 30, "end": 55})
    assert repo.publishing_approved(clip["id"])
    assert repo.clip(clip["id"])["start"] == 0
    repo.save_clip_edits(clip["id"], **{**args, "start": 2.5, "end": 22.25})
    changed = repo.clip(clip["id"])
    assert changed["start"] == 2.5 and changed["end"] == 22.25
    assert json.loads(changed["payload"])["start"] == 2.5
    assert changed["render_status"] == "pending" and changed["output_path"] is None
    assert not repo.publishing_approved(clip["id"])
    assert output.exists()


def test_lowered_spending_limits_apply_to_existing_workers(settings):
    from auto_clip.services.api_budget import UsageLedger, nano, pricing, CostProtectionError
    repo = Pipeline(settings).repository
    ledger = UsageLedger(settings)  # Represents an already running browser or worker.
    request_id, _ = ledger.reserve("first", "source", nano("0.20"), pricing(settings))
    repo.set_preference("technical_settings", {"daily_api_limit_usd": "0.10", "api_retry_attempts": 1})
    assert ledger.summary()["remaining"] == 0
    with pytest.raises(CostProtectionError, match="Daily API limit"):
        ledger.reserve("second", "source", nano("0.01"), pricing(settings))
    ledger.finish(request_id, "rejected")
    with pytest.raises(CostProtectionError, match="attempt"):
        ledger.reserve("first", "source", nano("0.01"), pricing(settings))


def test_editor_timeline_context_inspectors_review_and_publish(media_settings, quadrant_video, candidate, monkeypatch):
    pipeline = Pipeline(media_settings)
    repo = pipeline.repository
    source = IngestionService(media_settings, repo).import_local(quadrant_video, True)
    repo.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1.75})])
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert app.session_state["workspace"] == "Projects"
    assert not app.metric  # Spending belongs in Settings.
    navigate(app, "Editor")
    clip_id = app.session_state["active_clip"]
    assert not any(item.label == "Automatic captions" for item in app.checkbox)
    widget(app.slider, "Trim range (seconds)").set_value((0.25, 1.5)).run()
    assert widget(app.number_input, "Start (seconds)").value == 0.25
    widget(app.number_input, "Start (seconds)").set_value(0.4).run()
    assert widget(app.slider, "Trim range (seconds)").value == (0.4, 1.5)
    widget(app.radio, "Inspector").set_value("Metadata").run()
    assert not any(item.label == "Framing mode" for item in app.selectbox)
    widget(app.text_input, "Title").set_value("The best reaction").run()
    widget(app.text_input, "Hashtags").set_value("#gaming #reaction").run()
    widget(app.radio, "Inspector").set_value("Branding").run()
    widget(app.selectbox, "Branding preset").select("Prime Clips").run()
    widget(app.button, "Apply branding preset").click().run()
    widget(app.button, "Save Changes").click().run()
    assert repo.clip(clip_id)["start"] == 0.4
    assert json.loads(repo.clip(clip_id)["payload"])["title"] == "The best reaction"
    assert widget(app.button, "Approve Clip").disabled
    widget(app.button, "Render Preview").click().run()
    assert not app.error and not app.exception
    widget(app.button, "Approve Clip").click().run()
    assert repo.publishing_approved(clip_id)
    navigate(app, "Review")
    assert widget(app.button, "Approve for publishing").disabled
    widget(app.text_area, "Description").set_value("Publishing description")
    widget(app.button, "Save metadata").click().run()
    assert not repo.publishing_approved(clip_id)
    assert repo.clip(clip_id)["render_status"] == "rendered"
    widget(app.button, "Approve for publishing").click().run()
    navigate(app, "Publish")
    assert all(item.disabled for item in app.text_input)
    assert not any("Upload" in item.label for item in app.button)
    assert any("The best reaction" in item.value for item in app.markdown)
    assert not app.exception


def test_settings_defaults_and_model_pricing_survive_restart(media_settings, quadrant_video, monkeypatch):
    from decimal import Decimal
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    media_settings.api_input_usd_per_million = Decimal("123")
    media_settings.api_output_usd_per_million = Decimal("456")
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    path = str(Path(__file__).resolve().parents[1] / "app.py")
    app = AppTest.from_file(path, default_timeout=20).run()
    navigate(app, "Settings")
    widget(app.radio, "Settings section").set_value("AI and transcription").run()
    widget(app.text_input, "Default AI model").set_value("gpt-4.1-mini").run()
    widget(app.button, "Save AI settings").click().run()
    assert app.session_state.pipeline.settings.api_input_usd_per_million is None
    widget(app.radio, "Settings section").set_value("API usage and spending").run()
    widget(app.number_input, "Daily API limit (USD)").set_value(0.25).run()
    widget(app.button, "Save spending limits").click().run()
    restarted = AppTest.from_file(path, default_timeout=20).run()
    assert restarted.session_state.pipeline.settings.daily_api_limit_usd == Decimal("0.25")
    assert restarted.session_state.pipeline.settings.api_input_usd_per_million is None
    # The CLI and future pipelines must honor the same persisted spending cap.
    assert Pipeline(media_settings).settings.daily_api_limit_usd == Decimal("0.25")
    navigate(restarted, "Settings")
    widget(restarted.radio, "Settings section").set_value("Branding").run()
    widget(restarted.checkbox, "Apply branding automatically to new clips").uncheck().run()
    widget(restarted.button, "Save default branding").click().run()
    navigate(restarted, "Import")
    widget(restarted.button, "Create clip").click().run()
    assert not pipeline.repository.editor_settings(restarted.session_state["active_clip"]).watermark.path
    assert not restarted.exception
