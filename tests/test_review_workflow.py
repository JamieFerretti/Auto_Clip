from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.database import Repository
from auto_clip.pipeline import Pipeline
from auto_clip.services.ingestion import IngestionService
from test_clip_editor import widget, open_review, open_create
from test_framing import quadrant_video
from test_video_integration import media_settings, make_video


def test_trash_is_persistent_reversible_and_preserves_files_and_crops(settings, candidate, tmp_path):
    from auto_clip.framing import EditorSettings, Framing
    pipeline = Pipeline(settings)
    repo = pipeline.repository
    repo.add_source(id="s", source_url=None, video_id=None, title="Source", channel=None,
                    local_path="original.mp4", duration=180)
    repo.save_candidates("s", [candidate])
    clip_id = repo.clips()[0]["id"]
    crop = EditorSettings(framing=Framing(mode="facecam_gameplay", facecam_ratio=0.45))
    repo.save_editor_settings(clip_id, crop)
    repo.decide(clip_id, "selected")
    rendered = tmp_path / "existing.mp4"
    rendered.write_bytes(b"existing artifact")
    repo.render_status(clip_id, "rendered", str(rendered), "key")
    repo.trash_clip(clip_id)
    assert repo.clips() == []
    assert repo.clips("s", include_deleted=True)[0]["deleted"] == 1
    assert rendered.read_bytes() == b"existing artifact"
    with pytest.raises(ValueError, match="Trash"):
        pipeline.render_clip(clip_id)
    with pytest.raises(ValueError, match="Trash"):
        repo.decide(clip_id, "selected")
    restarted = Repository(repo.path)
    restarted.trash_clip(clip_id)  # Repeated deletion must retain the original state.
    restarted.restore_clip(clip_id)
    assert restarted.clip(clip_id)["approval"] == "selected"
    assert restarted.clip(clip_id)["output_path"] == str(rendered)
    assert restarted.editor_settings(clip_id) == crop


def test_workspace_navigation_drafts_and_source_scoping(media_settings, quadrant_video, candidate, monkeypatch, tmp_path):
    from test_clip_editor import navigate
    pipeline = Pipeline(media_settings)
    repo = pipeline.repository
    first = IngestionService(media_settings, repo).import_local(quadrant_video, True)
    second_path = tmp_path / "second-source.mp4"
    make_video(second_path, media_settings)
    second = IngestionService(media_settings, repo).import_local(second_path, True)
    repo.save_candidates(first["id"], [candidate.model_copy(update={"start": start, "end": start+0.5, "title": f"First-{index}"})
                                      for index, start in enumerate((0, 0.5, 1))])
    repo.save_candidates(second["id"], [candidate.model_copy(update={"start": 0, "end": 1, "title": "Other footage"})])
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    assert app.session_state["workspace"] == "Projects"
    assert not any(item.label == "Framing mode" for item in app.selectbox)
    widget(app.selectbox, "Current project").select(first["id"]).run()
    open_review(app)
    active = app.session_state["active_clip"]
    assert repo.clip(active)["source_id"] == first["id"]
    assert not any(item.label == "Generate Highlights" for item in app.button)
    widget(app.selectbox, "Framing mode").select("Facecam + Gameplay").run()
    widget(app.slider, "Facecam height (%)").set_value(45).run()
    widget(app.radio, "Inspector").set_value("Metadata").run()
    widget(app.text_input, "Title").set_value("My edited title").run()
    widget(app.radio, "Inspector").set_value("Framing").run()
    assert widget(app.slider, "Facecam height (%)").value == 45
    assert repo.editor_settings(active).framing.mode == "center"  # Still a draft.
    widget(app.button, "Next").click().run()
    assert app.warning and app.session_state["workspace"] == "Editor"
    widget(app.button, "Stay in editor").click().run()
    assert widget(app.slider, "Facecam height (%)").value == 45
    widget(app.button, "Next").click().run()
    widget(app.button, "Save and continue").click().run()
    assert app.session_state["active_clip"] != active
    assert repo.editor_settings(active).framing.facecam_ratio == 0.45
    assert repo.clip(active)["approval"] == "generated"
    assert 'My edited title' in repo.clip(active)["payload"]
    widget(app.button, "Prev").click().run()
    widget(app.slider, "Facecam height (%)").set_value(60).run()
    navigate(app, "Settings")
    widget(app.button, "Discard and continue").click().run()
    assert app.session_state["workspace"] == "Settings"
    open_review(app)
    assert widget(app.slider, "Facecam height (%)").value == 45
    widget(app.button, "Keep clip").click().run()
    navigate(app, "Review")
    assert widget(app.selectbox, "Review clip").value == active
    navigate(app, "Editor")
    widget(app.button, "Delete clip").click().run()
    assert repo.clip(active)["deleted"] == 1
    widget(app.selectbox, "Library filter").select("Trash").run()
    widget(app.button, "Restore clip").click().run()
    assert repo.clip(active)["deleted"] == 0
    widget(app.selectbox, "Library filter").select("Active").run()
    widget(app.selectbox, "Current project").select(second["id"]).run()
    assert repo.clip(app.session_state["active_clip"])["source_id"] == second["id"]
    assert not app.exception and not app.error


def test_manual_creation_opens_editor_and_preferences_survive(media_settings, quadrant_video, monkeypatch):
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    open_create(app, "Manual clipping")
    assert not any(item.label == "Generate Highlights" for item in app.button)
    widget(app.number_input, "Start (seconds)").set_value(0.5).run()
    widget(app.number_input, "End (seconds)").set_value(1.5).run()
    widget(app.button, "Create clip").click().run()
    assert app.session_state["workspace"] == "Editor"
    assert widget(app.selectbox, "Current project").value == source["id"]
    assert any(item.label == "Framing mode" for item in app.selectbox)
    assert not any(item.label == "Create clip" for item in app.button)
    assert pipeline.repository.editor_settings(app.session_state["active_clip"]).watermark.path.endswith("prime-clips.png")
    open_create(app, "Manual clipping")
    assert widget(app.number_input, "Start (seconds)").value == 0.5
    assert widget(app.number_input, "End (seconds)").value == 1.5
