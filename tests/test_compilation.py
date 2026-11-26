from pathlib import Path
import subprocess

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from auto_clip.config import Settings
from auto_clip.pipeline import Pipeline
from auto_clip.services.compilation import concatenate
from auto_clip.services.ingestion import IngestionService
from auto_clip.services.video import probe
from auto_clip.ui.compilation import reconcile_order
from test_clip_editor import widget, navigate
from test_framing import quadrant_video, image_array
from test_video_integration import media_settings


@pytest.mark.parametrize("cpu", [True, False])
def test_combined_video_order_audio_silence_and_cpu_fallback(media_settings, tmp_path, monkeypatch, cpu):
    red = tmp_path / "creator's red audio.mkv"
    blue = tmp_path / "blue silent.mp4"
    for path, color, audio in [(red, "red", True), (blue, "blue", False)]:
        args = [media_settings.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:size=320x180:rate=30"]
        if audio:
            args += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"]
        args += ["-t", "0.6", "-c:v", "libx264", "-pix_fmt", "yuv420p"]
        if audio:
            args += ["-c:a", "pcm_s16le"]
        subprocess.run(args+[str(path)], check=True)
    if not cpu:
        original = subprocess.Popen
        def fail_hardware(args, **kwargs):
            return original(["unavailable_encoder" if value == "h264_nvenc" else value for value in args], **kwargs)
        monkeypatch.setattr("auto_clip.services.compilation.subprocess.Popen", fail_hardware)
    output = tmp_path / "combined.mp4"
    messages = []
    concatenate([blue, red], output, media_settings, cpu=cpu, progress=messages.append)
    info = probe(output, media_settings)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["duration"] == pytest.approx(1.2, abs=0.1)
    assert info["audio"] and info["codec"] == "h264" and info["pixel_format"] == "yuv420p"
    if not cpu:
        assert "NVENC unavailable; retrying with CPU encoding" in messages
    for at, channel in [(0.2, 2), (0.85, 0)]:
        result = subprocess.run([media_settings.ffmpeg, "-v", "error", "-ss", str(at), "-i", str(output),
            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"], capture_output=True, check=True)
        pixel = image_array(result.stdout)[960, 540]
        assert pixel[channel] > 240 and sum(pixel)-pixel[channel] < 20
    audio = subprocess.run([media_settings.ffmpeg, "-v", "error", "-i", str(output), "-vn", "-ac", "1", "-ar", "48000",
        "-f", "f32le", "pipe:1"], capture_output=True, check=True).stdout
    samples = np.frombuffer(audio, np.float32)
    quiet = samples[int(.1*48000):int(.3*48000)]
    tone = samples[int(.8*48000):int(1.05*48000)]
    assert np.sqrt(np.mean(quiet**2)) < 0.001
    assert np.sqrt(np.mean(tone**2)) > 0.03
    frequency = np.fft.rfftfreq(len(tone), 1/48000)[np.argmax(np.abs(np.fft.rfft(tone)))]
    assert frequency == pytest.approx(440, abs=8)
    assert red.exists() and blue.exists()
    with pytest.raises(ValueError, match="at least one"):
        concatenate([], output, media_settings)
    before = output.read_bytes()
    with pytest.raises(ValueError, match="separate"):
        concatenate([output], output, media_settings)
    assert output.read_bytes() == before


def test_publish_order_selection_download_and_cache_survive_reopen(media_settings, quadrant_video, candidate, monkeypatch):
    pipeline = Pipeline(media_settings)
    repo = pipeline.repository
    source = IngestionService(media_settings, repo).import_local(quadrant_video, True)
    repo.save_candidates(source["id"], [candidate.model_copy(update={"start": i*.5, "end": i*.5+.5, "title": title})
        for i, title in enumerate(["First clip", "Second clip"])])
    clips = sorted(repo.clips(), key=lambda clip: clip["start"])
    ids = [clip["id"] for clip in clips]
    for clip_id in ids:
        repo.decide(clip_id, "selected")
        pipeline.render_clip(clip_id, cpu=True, progress=lambda _: None)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: media_settings))
    path = str(Path(__file__).resolve().parents[1]/"app.py")
    app = AppTest.from_file(path, default_timeout=30).run()
    navigate(app, "Publish")
    assert widget(app.button, "Random order").disabled is False
    app.button(key=f"compilation-down:{ids[0]}").click().run()
    assert repo.preference(f"compilation:{source['id']}")["order"] == ids[::-1]
    widget(app.button, "Random order").click().run()
    assert repo.preference(f"compilation:{source['id']}")["order"] == ids
    widget(app.button, "Reset to source order").click().run()
    widget(app.checkbox, "First clip").uncheck().run()
    assert widget(app.button, "Random order").disabled
    widget(app.button, "Build combined MP4").click().run()
    assert not app.exception and not app.error
    assert any(item.label == "Download combined MP4" for item in app.get("download_button"))
    output, _ = pipeline.compilation_plan(source["id"], [ids[1]])
    assert output.exists()
    stamp = output.stat().st_mtime_ns
    assert pipeline.combine_clips(source["id"], [ids[1]], cpu=True).stat().st_mtime_ns == stamp
    assert not any(repo.publishing_approved(clip_id) for clip_id in ids)  # Download isn't an upload approval.
    reopened = AppTest.from_file(path, default_timeout=30).run()
    navigate(reopened, "Publish")
    assert widget(reopened.checkbox, "First clip").value is False
    widget(reopened.checkbox, "First clip").check().run()
    assert not reopened.get("download_button")  # Different selection cannot download the stale file.
    forward, _ = pipeline.compilation_plan(source["id"], ids)
    reverse, _ = pipeline.compilation_plan(source["id"], ids[::-1])
    assert forward != reverse
    with pytest.raises(ValueError, match="at least one"):
        pipeline.compilation_plan(source["id"], [])
    with pytest.raises(ValueError, match="duplicate"):
        pipeline.compilation_plan(source["id"], [ids[0], ids[0]])
    with pytest.raises(ValueError, match="this project"):
        pipeline.compilation_plan("other-project", ids)
    repo.trash_clip(ids[0])
    with pytest.raises(ValueError, match="current kept render"):
        pipeline.compilation_plan(source["id"], ids)
    assert reconcile_order(["old", "b", "b"], ["a", "b", "c"]) == ["b", "a", "c"]
