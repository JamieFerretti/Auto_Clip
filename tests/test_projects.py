from concurrent.futures import Future
from pathlib import Path
import shutil

import pytest
from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.framing import EditorSettings, Framing
from auto_clip.pipeline import Pipeline
from auto_clip.services.api_budget import UsageLedger, nano, pricing
from auto_clip.services.ingestion import IngestionService
from test_clip_editor import widget, navigate
from test_framing import quadrant_video
from test_video_integration import media_settings, make_video


def test_project_trash_retains_clips_files_presets_and_api_spending(settings, candidate, tmp_path):
    pipeline = Pipeline(settings)
    repo = pipeline.repository
    footage, export = tmp_path / "footage.mp4", tmp_path / "export.mp4"
    footage.write_bytes(b"original")
    export.write_bytes(b"rendered")
    values = dict(id="source", source_url=None, video_id=None, title="Original title", channel="Creator", local_path=str(footage), duration=180)
    repo.add_source(**values)
    repo.name_project("source", "My project")
    repo.save_candidates("source", [candidate])
    clip = repo.clips()[0]
    editor = EditorSettings(framing=Framing(mode="facecam_gameplay", facecam_ratio=.45))
    repo.save_editor_settings(clip["id"], editor)
    repo.decide(clip["id"], "selected")
    repo.render_status(clip["id"], "rendered", str(export), "render-version")
    repo.approve_publishing(clip["id"])
    repo.add_feedback(clip["id"], "Good clip", "Useful reaction", ["streamer_reactions"])
    repo.record_analysis("source", {"accepted_count": 1}, [clip["id"]])
    repo.set_preference("compilation:source", {"order": [clip["id"]], "excluded": []})
    ledger = UsageLedger(settings)
    request_id, _ = ledger.reserve("analysis", "source", nano("0.10"), pricing(settings))
    ledger.finish(request_id, "uncertain")
    before = ledger.summary()
    repo.trash_project("source")
    assert repo.sources() == repo.clips() == []
    assert repo.sources(include_deleted=True)[0]["project_deleted"] == 1
    assert repo.clips("source", include_deleted=True)[0]["id"] == clip["id"]
    assert repo.editor_settings(clip["id"]) == editor
    assert not repo.publishing_approved(clip["id"])
    assert ledger.summary() == before
    for operation in [lambda: pipeline.render_clip(clip["id"]), lambda: pipeline.transcribe("source"),
            lambda: pipeline.compilation_plan("source", [clip["id"]]),
            lambda: repo.save_candidates("source", [candidate]), lambda: repo.save_editor_settings(clip["id"], editor)]:
        with pytest.raises(ValueError, match="Project Trash"):
            operation()
    repo.restore_project("source")
    assert repo.sources()[0]["project_name"] == "My project"
    assert repo.sources()[0]["title"] == "Original title"
    assert repo.clip(clip["id"])["render_status"] == "rendered"
    assert repo.analysis_runs("source") and repo.feedback_for_clips([clip["id"]])
    assert repo.preference("compilation:source")["order"] == [clip["id"]]
    repo.trash_project("source")
    repo.add_source(**values)  # Reimporting the same footage restores its existing project.
    assert len(repo.sources()) == len(repo.clips()) == 1
    assert ledger.summary() == before
    assert footage.read_bytes() == b"original" and export.read_bytes() == b"rendered"


def test_cannot_delete_a_project_while_processing(settings, candidate):
    repo = Pipeline(settings).repository
    repo.add_source(id="source", source_url=None, video_id=None, title="Source", channel=None, local_path="source.mp4", duration=180)
    repo.save_candidates("source", [candidate])
    repo.source_status("source", "analyzing")
    with pytest.raises(ValueError, match="processing"):
        repo.trash_project("source")
    repo.source_status("source", "analyzed")
    repo.render_status(repo.clips()[0]["id"], "rendering")
    with pytest.raises(ValueError, match="processing"):
        repo.trash_project("source")
    assert len(repo.sources()) == 1


def test_homepage_creates_named_local_projects_and_confirms_delete_restore(media_settings, quadrant_video, monkeypatch):
    pipeline = Pipeline(media_settings)
    first_file = media_settings.input_dir / "first.mp4"
    second_file = media_settings.input_dir / "second.mp4"
    shutil.copyfile(quadrant_video, first_file)
    make_video(second_file, media_settings)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=25).run()
    widget(app.button, "New project").click().run()
    assert app.session_state["workspace"] == "Projects"
    widget(app.text_input, "Project name (optional)").set_value("First project").run()
    widget(app.selectbox, "Video in input_videos").select(first_file).run()
    widget(app.checkbox, "I have permission to edit and redistribute this file").check().run()
    widget(app.button, "Add selected file to library").click().run()
    first = pipeline.repository.sources()[0]
    assert app.session_state["workspace"] == "Projects" and first["project_name"] == "First project"
    assert not any(item.label == "YouTube URL" for item in app.text_input)
    widget(app.button, "New project").click().run()
    widget(app.text_input, "Project name (optional)").set_value("Second project").run()
    widget(app.selectbox, "Video in input_videos").select(second_file).run()
    widget(app.checkbox, "I have permission to edit and redistribute this file").check().run()
    widget(app.button, "Add selected file to library").click().run()
    second = next(source for source in pipeline.repository.sources() if source["id"] != first["id"])
    assert len(pipeline.repository.sources()) == 2
    app.button(key=f"delete-project:{second['id']}").click().run()
    assert len(pipeline.repository.sources()) == 2  # Confirmation has not happened.
    widget(app.button, "Cancel deletion").click().run()
    app.button(key=f"delete-project:{second['id']}").click().run()
    widget(app.button, "Move project to Trash").click().run()
    assert len(pipeline.repository.sources()) == 1
    assert app.session_state["context_source"] == first["id"]
    assert "Second project" not in widget(app.selectbox, "Current project").options
    widget(app.radio, "Project view").set_value("Project Trash").run()
    app.button(key=f"restore-project:{second['id']}").click().run()
    assert len(pipeline.repository.sources()) == 2
    widget(app.radio, "Project view").set_value("Active projects").run()
    for source in [first, second]:
        app.button(key=f"delete-project:{source['id']}").click().run()
        widget(app.button, "Move project to Trash").click().run()
    assert pipeline.repository.sources() == []
    assert app.session_state["context_source"] is None
    assert any(item.label == "New project" for item in app.button)
    assert first_file.exists() and second_file.exists()
    assert not app.exception and not app.error


def test_homepage_youtube_creation_returns_home_with_name(media_settings, quadrant_video, monkeypatch):
    calls = []
    class CompletedDownload:
        def __init__(self, service, url, authorized):
            calls.append((url, authorized))
            self.future = Future()
            self.future.set_result(IngestionService(service.settings, service.repository).import_local(quadrant_video, authorized))
        def status(self):
            return "Download complete", 100
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    monkeypatch.setattr("auto_clip.ui.import_video.DownloadJob", CompletedDownload)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=25).run()
    widget(app.button, "New project").click().run()
    widget(app.text_input, "Project name (optional)").set_value("YouTube project").run()
    widget(app.text_input, "YouTube URL").set_value("https://youtu.be/abcdefghijk").run()
    widget(app.checkbox, "I have permission to download, edit and redistribute this video").check().run()
    widget(app.button, "Download MP4 and add to library").click().run()
    assert calls == [("https://youtu.be/abcdefghijk", True)]
    assert app.session_state["workspace"] == "Projects"
    assert app.session_state.pipeline.repository.sources()[0]["project_name"] == "YouTube project"
    assert not app.session_state["create_project"]
    assert not app.exception and not app.error


def test_other_session_project_deletion_clears_stale_editor_context(media_settings, quadrant_video, candidate, monkeypatch):
    pipeline = Pipeline(media_settings)
    repo = pipeline.repository
    source = IngestionService(media_settings, repo).import_local(quadrant_video, True)
    repo.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1})])
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=25).run()
    navigate(app, "Editor")
    widget(app.selectbox, "Framing mode").select("Manual crop").run()
    repo.trash_project(source["id"])
    app.session_state["pending_navigation"] = {"workspace": "Editor", "source_id": source["id"], "clip_id": repo.clips(include_deleted=True)[0]["id"]}
    app.run()
    assert app.session_state["workspace"] == "Projects"
    assert "active_clip" not in app.session_state
    assert not app.exception
