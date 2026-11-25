import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image
import pytest

from auto_clip.database import Repository
from auto_clip.framing import CropRegion, EditorSettings, Framing, Watermark, Captions, crop_rectangle, panel_heights
from auto_clip.models import Transcript, Segment, Word
from auto_clip.services.video import preview, render, probe, source_preview
from test_video_integration import media_settings


@pytest.fixture
def quadrant_video(media_settings, tmp_path):
    path = tmp_path / "quadrant source.mp4"
    subprocess.run([media_settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=red:size=640x360:rate=30,drawbox=x=320:y=0:w=320:h=180:color=green:t=fill,drawbox=x=0:y=180:w=320:h=180:color=blue:t=fill,drawbox=x=320:y=180:w=320:h=180:color=yellow:t=fill",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
    return path


def split_settings(ratio=0.3):
    return EditorSettings(framing=Framing(mode="facecam_gameplay", facecam_ratio=ratio,
        facecam=CropRegion(x=0.25, y=0.25, width=0.5, height=0.5),
        gameplay=CropRegion(x=0.75, y=0.75, width=0.5, height=0.5)))


def image_array(data):
    from io import BytesIO
    return np.asarray(Image.open(BytesIO(data)).convert("RGB")).astype(float)


def rendered_frame(path, settings):
    result = subprocess.run([settings.ffmpeg, "-v", "error", "-i", str(path), "-frames:v", "1",
        "-f", "image2pipe", "-vcodec", "png", "pipe:1"], capture_output=True, check=True)
    return image_array(result.stdout)


@pytest.mark.parametrize("ratio", [0.3, 0.45])
def test_preview_matches_actual_stacked_output_and_audio(media_settings, quadrant_video, tmp_path, ratio):
    editor = split_settings(ratio)
    predicted = image_array(preview(quadrant_video, 0, 1, media_settings, editor))
    output = tmp_path / "stacked.mp4"
    render(quadrant_video, output, 0, 1, media_settings, editor=editor, cpu=True)
    actual = rendered_frame(output, media_settings)
    top, bottom = panel_heights(1920, ratio)
    assert top + bottom == 1920 and top % 2 == bottom % 2 == 0
    assert predicted.shape == actual.shape == (1920, 1080, 3)
    # Red facecam above yellow gameplay with the boundary at the requested height.
    assert actual[top-5, 540, 0] > 240 and actual[top-5, 540, 1] < 10
    assert actual[top+5, 540, :2].min() > 240 and actual[top+5, 540, 2] < 10
    assert np.abs(predicted-actual).mean() < 2
    assert probe(output, media_settings)["audio"] is True
    # Actual source crop boxes also render through FFmpeg.
    assert image_array(source_preview(quadrant_video, 0, media_settings, editor)).shape == (360, 640, 3)


def test_independent_position_and_zoom(media_settings, quadrant_video):
    editor = split_settings()
    editor.framing.facecam.x = 0.75
    editor.framing.facecam.zoom = 2
    result = image_array(preview(quadrant_video, 0, 1, media_settings, editor))
    assert result[100, 540, 1] > 100 and result[100, 540, 0] < 10  # green facecam
    assert result[1000, 540, :2].min() > 240  # unchanged yellow gameplay


def test_overlays_apply_after_stack_and_match_preview(media_settings, quadrant_video, tmp_path):
    mark_path = tmp_path / "watermark with spaces.png"
    Image.new("RGBA", (100, 50), (255, 0, 255, 255)).save(mark_path)
    editor = split_settings()
    editor.watermark = Watermark(path=str(mark_path), x=0, y=1, width=0.2)
    editor.captions = Captions(enabled=True, x=0.5, y=0.5)
    transcript = Transcript(source_hash="test", model="test", language="en", duration=2,
        segments=[Segment(start=0, end=2, text="Caption test", words=[Word(start=0, end=2, text="Caption test")])])
    predicted = image_array(preview(quadrant_video, 0, 1, media_settings, editor, transcript))
    assert predicted[1900, 20, 0] > 240 and predicted[1900, 20, 2] > 240
    # White glyphs are centered at the final video's midpoint, below the split.
    assert ((predicted[900:1020, 300:780] > 220).all(axis=2)).any()
    output = tmp_path / "overlays.mp4"
    render(quadrant_video, output, 0, 1, media_settings, editor=editor, transcript=transcript, cpu=True)
    assert np.abs(predicted-rendered_frame(output, media_settings)).mean() < 2


def test_geometry_bounds_and_tiny_region_rejected():
    for x, y in [(0, 0), (1, 1), (0.5, 0.5)]:
        a, b, w, h = crop_rectangle(CropRegion(x=x, y=y, zoom=2), 1920, 1080, 1080, 576)
        assert a >= 0 and b >= 0 and a+w <= 1920 and b+h <= 1080
        assert all(v % 2 == 0 for v in (a, b, w, h))
    with pytest.raises(ValueError, match="two source pixels"):
        crop_rectangle(CropRegion(width=0.001, zoom=10), 640, 360, 1080, 576)


def test_caption_timing_is_relative_to_clip_and_text_cannot_inject_ass():
    from auto_clip.services.captions import caption_ass
    transcript = Transcript(source_hash="test", model="test", language="en", duration=30,
        segments=[Segment(start=10, end=15, text="Test", words=[Word(start=10, end=15, text="{\\pos(0,0)}Hello")])])
    output = caption_ass(transcript, 12, 14, Captions(x=0.5, y=0.6), 1080, 1920)
    assert "Dialogue: 0,0:00:00.00,0:00:02.00" in output
    assert "{\\an5\\pos(540,1152)}" in output
    assert "{\\pos(0,0)}" not in output


def test_persist_settings_presets_and_invalidate_approval(settings, candidate):
    path = settings.data_dir / "test.sqlite3"
    repo = Repository(path)
    repo.add_source(id="s", source_url=None, video_id=None, title="source", channel="Creator",
                    local_path="source.mp4", duration=180)
    repo.save_candidates("s", [candidate, candidate.model_copy(update={"start": 30, "end": 55})])
    first, second = repo.clips()
    repo.render_status(first["id"], "rendered", "old.mp4", "old-key")
    with repo.connect() as db:
        db.execute("UPDATE clip_settings SET settings=?,upload_approved=1 WHERE clip_id=?",
                   (json.dumps({"future_setting": {"keep": True}}), first["id"]))
    editor = split_settings(0.4)
    repo.save_editor_settings(first["id"], editor)
    repo.save_preset("Creator", "Gaming", editor.framing)
    restarted = Repository(path)
    assert restarted.editor_settings(first["id"]) == editor
    assert restarted.editor_settings(second["id"]).framing.mode == "center"
    assert restarted.presets("Creator")["Gaming"] == editor.framing
    assert restarted.presets("Someone else") == {}
    assert restarted.clip(first["id"])["output_path"] is None
    with restarted.connect() as db:
        row = db.execute("SELECT * FROM clip_settings WHERE clip_id=?", (first["id"],)).fetchone()
        assert row["upload_approved"] == 0
        assert json.loads(row["settings"])["future_setting"] == {"keep": True}


def test_real_nvenc_failure_retries_cpu(media_settings, quadrant_video, tmp_path, monkeypatch):
    original = subprocess.Popen

    def fail_hardware(args, **kwargs):
        args = ["nonexistent_encoder" if item == "h264_nvenc" else item for item in args]
        return original(args, **kwargs)

    monkeypatch.setattr("auto_clip.services.video.subprocess.Popen", fail_hardware)
    messages = []
    output = tmp_path / "fallback.mp4"
    render(quadrant_video, output, 0, 0.5, media_settings, editor=split_settings(), progress=messages.append)
    assert "NVENC unavailable; retrying with CPU encoding" in messages
    assert "Rendering with libx264" in messages
    assert probe(output, media_settings)["width"] == 1080
