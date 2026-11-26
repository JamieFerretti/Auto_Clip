from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.models import CandidateBatch
from auto_clip.pipeline import Pipeline
from auto_clip.services.highlights import HighlightService
from auto_clip.services.ingestion import IngestionService
from auto_clip.services.transcription import TranscriptionService
from test_ai_panel import finish_job
from test_clip_editor import widget, open_create
from test_framing import quadrant_video
from test_video_integration import media_settings


def test_modes_short_opt_in_audio_feedback_and_evaluation_preserve_cost_guards(media_settings, quadrant_video, candidate, monkeypatch):
    media_settings.openai_api_key = "test-not-a-real-key"
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, *args, **kwargs):
            return iter([SimpleNamespace(start=0, end=2, text="A funny fail.", words=[
                SimpleNamespace(start=0, end=1, word="A funny"), SimpleNamespace(start=1, end=2, word="fail.")])]), SimpleNamespace(language="en")

    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate.model_copy(update={"end": 2})]))
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    monkeypatch.setattr("auto_clip.pipeline.TranscriptionService", lambda s: TranscriptionService(s, Model))
    monkeypatch.setattr("auto_clip.pipeline.HighlightService", lambda s: HighlightService(s, client))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_create(app)
    assert widget(app.number_input, "Minimum clip length (seconds)").min == 20
    assert app.multiselect[0].value == ["funny_moments", "streamer_reactions"]
    widget(app.checkbox, "Allow shorter clips (under 20 seconds)").check().run()
    widget(app.number_input, "Minimum clip length (seconds)").set_value(1).run()
    widget(app.number_input, "Maximum clip length (seconds)").set_value(2).run()
    widget(app.text_area, "Custom selection instructions (optional)").set_value("Prefer funny failed escapes").run()
    widget(app.checkbox, "Use local audio cues (experimental)").check().run()
    assert widget(app.button, "Generate Highlights").disabled
    widget(app.checkbox, "I authorize paid OpenAI API requests for this analysis").check().run()
    widget(app.checkbox, "I confirm this multi-request or expensive batch within the daily limit").check().run()
    widget(app.button, "Generate Highlights").click().run()
    finish_job(app)
    assert not app.exception and not app.error
    assert client.responses.parse.call_count == 1
    text = client.responses.parse.call_args.kwargs["input"]
    assert "local_audio" in text and "funny failed escapes" in text
    runs = pipeline.repository.analysis_runs(source["id"])
    assert len(runs) == 1 and runs[0]["report"]["duration_compliance"]
    widget(app.selectbox, "Clip feedback").select("Not funny").run()
    widget(app.button, "Save clip feedback").click().run()
    assert pipeline.repository.feedback_summary(["funny_moments"])["same_modes"] == {"Not funny": 1}
    open_create(app)
    widget(app.button, "Use cached AI analysis only").click().run()
    # New feedback intentionally changes the prompt; cache-only must stop rather
    # than silently spend another API call on the changed analysis context.
    if "analysis_job" in app.session_state:
        try:
            app.session_state["analysis_job"].future.result(timeout=10)
        except ValueError:
            pass
    app.run()
    assert client.responses.parse.call_count == 1
    assert not app.exception
