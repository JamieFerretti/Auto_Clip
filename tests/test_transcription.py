from types import SimpleNamespace

from auto_clip.services.transcription import TranscriptionService


def test_lazy_gpu_failure_retries_on_cpu_and_caches(settings):
    devices = []

    class FakeModel:
        def __init__(self, name, device, compute_type, download_root):
            devices.append(device)
            self.device = device

        def transcribe(self, path, **kwargs):
            assert kwargs["word_timestamps"] is True

            def segments():
                if self.device == "cuda":
                    raise RuntimeError("missing CUDA runtime")
                yield SimpleNamespace(start=0, end=5, text="hello",
                    words=[SimpleNamespace(start=0, end=5, word="hello")])

            return segments(), SimpleNamespace(language="en")

    source = {"id": "hash", "local_path": "authorized.mp4", "duration": 30}
    service = TranscriptionService(settings, FakeModel)
    first, path = service.transcribe(source)
    second, same_path = service.transcribe(source)
    assert first == second
    assert path == same_path and path.exists()
    assert devices == ["cuda", "cpu"]
    assert first.segments[0].words[0].start == 0
