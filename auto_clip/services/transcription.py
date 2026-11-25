from auto_clip.files import cache_key, write_json
from auto_clip.models import Segment, Transcript, Word


class TranscriptionService:
    def __init__(self, settings, model_factory=None):
        self.settings = settings
        self.model_factory = model_factory

    def transcribe(self, source, progress=print):
        settings = self.settings
        key = cache_key([source["id"], settings.whisper_model, "en", "word-timestamps-v1"])
        path = settings.data_dir / "transcripts" / f"{key}.json"
        if path.exists():
            transcript = Transcript.model_validate_json(path.read_text(encoding="utf-8"))
            if transcript.source_hash != source["id"]:
                raise ValueError("Cached transcript belongs to another source")
            progress("Using cached transcript")
            return transcript, path
        factory = self.model_factory
        if factory is None:
            from faster_whisper import WhisperModel
            factory = WhisperModel
        devices = ["cpu"] if settings.device == "cpu" else ["cuda", "cpu"]
        for device in devices:
            try:
                progress(f"Transcribing with {settings.whisper_model} on {device}; first use may download model weights")
                model = factory(settings.whisper_model, device=device,
                                compute_type="float16" if device == "cuda" else "int8",
                                download_root=str(settings.data_dir / "models"))
                raw_segments, info = model.transcribe(source["local_path"], language="en",
                                                     word_timestamps=True, vad_filter=True)
                segments = []
                # Iteration performs inference, so GPU fallback must cover this loop too.
                for segment in raw_segments:
                    segments.append(Segment(start=segment.start, end=segment.end, text=segment.text,
                        words=[Word(start=w.start, end=w.end, text=w.word) for w in (segment.words or [])]))
                    progress(f"Transcription: {min(100, int(segment.end/source['duration']*100))}%")
                transcript = Transcript(source_hash=source["id"], model=settings.whisper_model,
                    language=info.language, duration=source["duration"], segments=segments)
                if not segments:
                    raise ValueError("No speech was detected in this source")
                write_json(path, transcript.model_dump())
                return transcript, path
            except (RuntimeError, OSError, ValueError) as exc:
                if device == "cuda":
                    progress("CUDA transcription unavailable; retrying on CPU")
                else:
                    raise ValueError("Local transcription failed; check model availability and source audio") from exc
            finally:
                # Release the GPU model before the CPU retry or the next pipeline stage.
                if "model" in locals():
                    del model
        raise ValueError("No transcription device available")
