from pathlib import Path

from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.pipeline import Pipeline
from auto_clip.services.ingestion import IngestionService
from test_framing import quadrant_video
from test_video_integration import media_settings


def widget(elements, label):
    return next(element for element in elements if element.label == label)


def open_review(app):
    navigate(app, "Editor")
    return app


def open_create(app, method="AI clipping"):
    navigate(app, "Import")
    widget(app.radio, "Clipping method").set_value(method).run()
    return app


def navigate(app, workspace):
    button = widget(app.button, workspace)
    if not button.disabled:
        button.click().run()
    return app


def test_editor_saves_split_settings_and_reopens_with_presets(media_settings, quadrant_video, candidate, monkeypatch):
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1})])
    clip = pipeline.repository.clips()[0]
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_review(app)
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
    assert pipeline.repository.source(source["id"])["channel"] == "Test Creator"
    assert "Test Creator" in widget(app.selectbox, "Browse saved creators").options
    widget(app.button, "Reset crop").click().run()
    assert widget(app.slider, "Facecam height (%)").value == 30
    widget(app.selectbox, "Saved preset").select("Gaming").run()
    widget(app.button, "Apply crop preset").click().run()
    assert widget(app.slider, "Facecam height (%)").value == 45
    widget(app.button, "Save Changes").click().run()
    assert not app.exception and not app.error
    reopened = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_review(reopened)
    assert not reopened.exception and not reopened.error
    assert widget(reopened.selectbox, "Framing mode").value == "Facecam + Gameplay"
    assert widget(reopened.slider, "Facecam height (%)").value == 45
    assert widget(reopened.text_input, "Creator").value == "Test Creator"
    assert "Gaming" in widget(reopened.selectbox, "Saved preset").options


def test_manual_draft_save_render_current_split_and_hide_stale_output(media_settings, quadrant_video, monkeypatch):
    import numpy as np
    import subprocess
    from test_framing import image_array, rendered_frame
    from auto_clip.services.video import preview

    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app_path = str(Path(__file__).resolve().parents[1] / "app.py")
    app = AppTest.from_file(app_path, default_timeout=30).run()
    navigate(app, "Import")
    assert widget(app.radio, "Clipping method").value == "Manual clipping"
    widget(app.number_input, "Start (seconds)").set_value(0.25).run()
    widget(app.number_input, "End (seconds)").set_value(1.75).run()
    widget(app.button, "Create clip").click().run()
    clip_id = app.session_state["active_clip"]
    widget(app.selectbox, "Framing mode").select("Facecam + Gameplay").run()
    widget(app.slider, "Facecam height (%)").set_value(45).run()
    # Save Changes persists the draft across a fresh browser session.
    widget(app.button, "Save Changes").click().run()
    reopened = AppTest.from_file(app_path, default_timeout=30).run()
    open_review(reopened)
    assert widget(reopened.selectbox, "Framing mode").value == "Facecam + Gameplay"
    assert widget(reopened.slider, "Facecam height (%)").value == 45
    widget(app.button, "Render Preview").click().run()
    assert not app.exception and not app.error
    assert widget(app.radio, "Preview").value == "Rendered clip"
    assert len(app.get("video")) == 1
    assert not app.get("image")
    clip = pipeline.repository.clip(clip_id)
    output = Path(clip["output_path"])
    editor = pipeline.repository.editor_settings(clip_id)
    predicted = image_array(preview(Path(source["local_path"]), 0.25, 1.75, media_settings, editor))
    assert np.abs(predicted-rendered_frame(output, media_settings)).mean() < 2
    audio = subprocess.run([media_settings.ffmpeg, "-v", "error", "-i", str(output), "-vn",
        "-f", "f32le", "-ac", "2", "-ar", "48000", "pipe:1"], capture_output=True, check=True).stdout
    samples = np.frombuffer(audio, dtype=np.float32)
    assert len(samples) >= 48000 * 2  # Real decoded samples, not only a stream header.
    assert np.sqrt(np.mean(samples**2)) > 0.01
    widget(app.slider, "Facecam height (%)").set_value(60).run()
    assert len(app.get("video")) == 0  # Never show an old render as current.
    assert pipeline.repository.clip(clip_id)["render_status"] == "rendered"  # Unsaved edits don't mutate saved media.
    widget(app.button, "Save Changes").click().run()
    assert pipeline.repository.clip(clip_id)["render_status"] == "pending"
    widget(app.radio, "Preview").set_value("Crop & composition").run()
    assert len(app.get("video")) == 0 and len(app.get("image")) == 1  # source is a crop component
    assert not app.exception and not app.error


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
    navigate(app, "Import")
    assert not app.exception
    assert widget(app.button, "Download MP4 and add to library").disabled
    widget(app.text_input, "YouTube URL").set_value("https://youtu.be/abcdefghijk").run()
    assert widget(app.button, "Download MP4 and add to library").disabled
    widget(app.checkbox, "I have permission to download, edit and redistribute this video").check().run()
    widget(app.button, "Download MP4 and add to library").click().run()
    assert calls == [("https://youtu.be/abcdefghijk", True)]
    assert not app.exception and not app.error
    assert widget(app.selectbox, "Current project").value
    assert widget(app.selectbox, "Video in input_videos").value
    widget(app.checkbox, "I have permission to edit and redistribute this file").check().run()
    widget(app.button, "Add selected file to library").click().run()
    assert not app.exception and not app.error
    assert len(app.session_state.pipeline.repository.sources()) == 1
    widget(app.radio, "Clipping method").set_value("Manual clipping").run()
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
    open_review(app)
    widget(app.radio, "Inspector").set_value("Captions").run()
    widget(app.checkbox, "Automatic captions").check().run()
    widget(app.button, "Save Changes").click().run()
    widget(app.button, "Render Preview").click().run()
    assert app.error  # Explicit caption requirement, without an API call.
    assert not app.exception
    widget(app.button, "Transcribe video").click().run()
    assert not app.error and not app.exception
    saved = pipeline.repository.source(source["id"])
    assert saved["status"] == "transcribed"
    assert Path(saved["transcript_path"]).is_file()
    # Cached transcript is reused on another click, without loading the speech model.
    widget(app.button, "Transcribe video").click().run()
    assert len(factory_calls) == 1
    widget(app.button, "Render Preview").click().run()
    assert not app.error and not app.exception
    assert pipeline.repository.clip(clip["id"])["render_status"] == "rendered"
    highlights.assert_not_called()
