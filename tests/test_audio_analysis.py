import wave
from unittest.mock import patch

import numpy as np

from auto_clip.models import Transcript, Segment, Word
from auto_clip.services.audio_analysis import AudioAnalysisService, audio_summary
from test_video_integration import media_settings


def test_local_audio_peaks_quiet_and_cache_without_network(media_settings, tmp_path):
    sample_rate = 16000
    time = np.arange(sample_rate*3)/sample_rate
    amplitude = np.where(time < 1, 0, np.where(time < 2, 0.05, 0.8))
    samples = (np.sin(time*2*np.pi*440)*amplitude*32767).astype("<i2")
    path = tmp_path / "local speech cue fixture.wav"
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(samples.tobytes())
    source = {"id": "fixture", "local_path": str(path), "duration": 3}
    service = AudioAnalysisService(media_settings)
    result = service.analyze(source)
    assert len(result["windows"]) == 3
    assert result["windows"][0]["quiet"] is True
    assert result["windows"][2]["rms"] > result["windows"][1]["rms"]*10
    assert result["windows"][2]["change_db"] > 8
    with patch("auto_clip.services.audio_analysis.subprocess.Popen", side_effect=AssertionError("Cache should avoid decoding")):
        assert service.analyze(source) == result
    transcript = Transcript(source_hash="fixture", model="test", language="en", duration=3,
        segments=[Segment(start=1, end=3, text="A reaction.", words=[Word(start=1, end=3, text="A reaction.")])])
    summary = audio_summary(result, transcript)
    assert summary["quiet_fraction"] > 0
    assert summary["speech_fraction"] == 0.667
    assert summary["cues"] and summary["laughter"] == summary["shouting"] == summary["emotion"] == "unknown"
    assert "explosions" in summary["limitations"]
