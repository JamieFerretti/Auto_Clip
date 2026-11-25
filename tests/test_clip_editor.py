from pathlib import Path

from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.pipeline import Pipeline
from auto_clip.services.ingestion import IngestionService
from test_framing import quadrant_video
from test_video_integration import media_settings


def widget(elements, label):
    return next(element for element in elements if element.label == label)


def test_editor_saves_split_settings_and_reopens_with_presets(media_settings, quadrant_video, candidate, monkeypatch):
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1})])
    clip = pipeline.repository.clips()[0]
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    assert not app.exception and not app.error
    widget(app.selectbox, "Framing mode").select("Facecam + Gameplay").run()
    assert not app.exception and not app.error
    assert widget(app.slider, "Facecam height (%)").value == 30
    widget(app.slider, "Facecam height (%)").set_value(45).run()
    widget(app.button, "Save Changes").click().run()
    assert pipeline.repository.editor_settings(clip["id"]).framing.facecam_ratio == 0.45
    widget(app.text_input, "Creator").set_value("Test Creator").run()
    widget(app.text_input, "Preset name").set_value("Gaming").run()
    widget(app.button, "Save current crop as preset").click().run()
    assert "Gaming" in pipeline.repository.presets("Test Creator")
    widget(app.button, "Reset crop").click().run()
    assert widget(app.slider, "Facecam height (%)").value == 30
    widget(app.selectbox, "Saved preset").select("Gaming").run()
    widget(app.button, "Apply crop preset").click().run()
    assert widget(app.slider, "Facecam height (%)").value == 45
    assert not app.exception and not app.error
    reopened = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    assert not reopened.exception and not reopened.error
    assert widget(reopened.selectbox, "Framing mode").value == "Facecam + Gameplay"
    assert widget(reopened.slider, "Facecam height (%)").value == 45


def test_youtube_import_ui_and_local_folder_import(media_settings, quadrant_video, monkeypatch):
    from concurrent.futures import Future
    import shutil

    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    copied = media_settings.input_dir / "downloaded.mp4"
    shutil.copyfile(quadrant_video, copied)
    calls = []

    class CompletedJob:
        def __init__(self, service, url, authorized):
            calls.append((url, authorized))
            source = IngestionService(service.settings, service.repository).import_local(copied, authorized,
                source_url=url, metadata={"title": "Downloaded test", "channel": "Creator"})
            self.future = Future()
            self.future.set_result(source)

        def status(self):
            return "Download complete", 100

    monkeypatch.setattr("auto_clip.ui.import_video.DownloadJob", CompletedJob)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    assert not app.exception
    assert widget(app.button, "Download MP4 and add to library").disabled
    widget(app.text_input, "YouTube URL").set_value("https://youtu.be/abcdefghijk").run()
    assert widget(app.button, "Download MP4 and add to library").disabled
    widget(app.checkbox, "I have permission to download, edit and redistribute this video").check().run()
    widget(app.button, "Download MP4 and add to library").click().run()
    assert calls == [("https://youtu.be/abcdefghijk", True)]
    assert not app.exception and not app.error
    assert widget(app.selectbox, "Source video").value
    assert widget(app.selectbox, "Video in input_videos").value
    widget(app.checkbox, "I have permission to edit and redistribute this file").check().run()
    widget(app.button, "Add selected file to library").click().run()
    assert not app.exception and not app.error
    assert len(app.session_state.pipeline.repository.sources()) == 1
    widget(app.button, "Create clip").click().run()
    assert widget(app.selectbox, "Framing mode").value == "Center crop"
    assert not app.exception and not app.error


def test_caption_transcribe_button_generates_persistent_transcript_without_ai(media_settings, quadrant_video, candidate, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from auto_clip.services.transcription import TranscriptionService

    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1})])
    clip = pipeline.repository.clips()[0]
    factory_calls = []

    class SpeechModel:
        def __init__(self, *args, **kwargs):
            factory_calls.append(kwargs)

        def transcribe(self, *args, **kwargs):
            return iter([SimpleNamespace(start=0, end=1, text="Caption test", words=[
                SimpleNamespace(start=0, end=0.5, word="Caption"),
                SimpleNamespace(start=0.5, end=1, word="test")])]), SimpleNamespace(language="en")

    highlights = Mock()
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    monkeypatch.setattr("auto_clip.pipeline.TranscriptionService", lambda settings: TranscriptionService(settings, SpeechModel))
    monkeypatch.setattr("auto_clip.pipeline.HighlightService", highlights)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    widget(app.checkbox, "Automatic captions").check().run()
    widget(app.checkbox, "Keep this clip for rendering").check().run()
    assert widget(app.button, "Save and Render Clip").disabled
    assert not app.error and not app.exception
    widget(app.button, "Transcribe video").click().run()
    assert not app.error and not app.exception
    saved = pipeline.repository.source(source["id"])
    assert saved["status"] == "transcribed"
    assert Path(saved["transcript_path"]).is_file()
    assert not widget(app.button, "Save and Render Clip").disabled
    # Cached transcript is reused on another click, without loading the speech model.
    widget(app.button, "Transcribe video").click().run()
    assert len(factory_calls) == 1
    widget(app.button, "Save and Render Clip").click().run()
    assert not app.error and not app.exception
    assert pipeline.repository.clip(clip["id"])["render_status"] == "rendered"
    highlights.assert_not_called()
