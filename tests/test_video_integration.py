from pathlib import Path
import shutil
import subprocess

import pytest

from auto_clip.models import CandidateBatch, SelectionOptions
from auto_clip.pipeline import Pipeline
from auto_clip.services.highlights import HighlightService
from auto_clip.services.ingestion import IngestionService
from auto_clip.services.transcription import TranscriptionService
from auto_clip.services.video import probe, render


@pytest.fixture
def media_settings(settings):
    from auto_clip.config import Settings
    configured = Settings.load()
    settings.ffmpeg = configured.ffmpeg
    settings.ffprobe = configured.ffprobe
    if not shutil.which(settings.ffmpeg) or not shutil.which(settings.ffprobe):
        pytest.skip("Set FFMPEG_PATH and FFPROBE_PATH to run real media tests")
    return settings


def make_video(path, settings):
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


def test_real_import_extract_and_validate(media_settings, tmp_path):
    settings = media_settings
    source = tmp_path / "sample with spaces.mp4"
    make_video(source, settings)
    pipeline = Pipeline(settings)
    ingested = IngestionService(settings, pipeline.repository).import_local(source, True)
    assert ingested["duration"] == pytest.approx(3, abs=0.1)
    # Exercise Faster-Whisper's real PyAV decoder to catch dependency API changes.
    from faster_whisper.audio import decode_audio
    audio = decode_audio(str(source), sampling_rate=16000)
    assert len(audio) == pytest.approx(48000, abs=1600)
    output = tmp_path / "vertical output.mp4"
    messages = []
    render(Path(ingested["local_path"]), output, 0.5, 2.5, settings, progress=messages.append)
    assert "Rendering with h264_nvenc" in messages
    info = probe(output, settings)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["duration"] == pytest.approx(2, abs=0.1)
    assert info["codec"] == "h264" and info["audio"] is True
    assert info["pixel_format"] == "yuv420p"
    assert source.exists()
    with pytest.raises(ValueError, match="outside"):
        render(source, tmp_path / "invalid.mp4", 2, 10, settings)


def test_pipeline_with_mocked_speech_and_ai_real_media(media_settings, tmp_path, monkeypatch, candidate):
    from types import SimpleNamespace
    from unittest.mock import Mock
    settings = media_settings
    source = tmp_path / "synthetic.mp4"
    make_video(source, settings)
    pipeline = Pipeline(settings)
    imported = IngestionService(settings, pipeline.repository).import_local(source, True)

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, *args, **kwargs):
            return iter([SimpleNamespace(start=0, end=3, text="Synthetic transcript for testing",
                words=[SimpleNamespace(start=0, end=1, word="Synthetic"),
                       SimpleNamespace(start=1, end=3, word="transcript")])]), SimpleNamespace(language="en")

    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(
        clips=[candidate.model_copy(update={"start": 0.5, "end": 2.5})]))
    monkeypatch.setattr("auto_clip.pipeline.TranscriptionService", lambda s: TranscriptionService(s, Model))
    monkeypatch.setattr("auto_clip.pipeline.HighlightService", lambda s: HighlightService(s, client))
    clips = pipeline.analyze(imported["id"], SelectionOptions(min_duration=1, max_duration=3, allow_short_clips=True), allow_api=True)
    clip = clips[0]
    with pytest.raises(ValueError, match="Select"):
        pipeline.render_clip(clip["id"], cpu=True)
    pipeline.repository.decide(clip["id"], "selected")
    rendered = pipeline.render_clip(clip["id"], cpu=True)
    previous_time = rendered.stat().st_mtime_ns
    assert pipeline.render_clip(clip["id"], cpu=True).stat().st_mtime_ns == previous_time
    assert pipeline.repository.source(imported["id"])["status"] == "analyzed"
    assert pipeline.repository.clip(clip["id"])["render_status"] == "rendered"
    assert client.responses.parse.call_count == 1
