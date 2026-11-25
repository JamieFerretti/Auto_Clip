from pathlib import Path

from auto_clip.database import Repository
from auto_clip.files import cache_key, file_hash
from auto_clip.models import Transcript, SelectionOptions, Candidate
from auto_clip.services.highlights import HighlightService, PROMPT_VERSION
from auto_clip.services.selection import duration_valid
from auto_clip.services.audio_analysis import AudioAnalysisService, audio_summary
from auto_clip.services.api_budget import settings_for_model
from auto_clip.services.transcription import TranscriptionService
from auto_clip.services.video import probe, render


class Pipeline:
    def __init__(self, settings):
        self.settings = settings
        settings.prepare()
        self.repository = Repository(settings.data_dir / "auto_clip.sqlite3")

    def transcribe(self, source_id, progress=print):
        """Generate and register a local transcript without running AI analysis."""
        source = self.repository.source(source_id)
        try:
            if not probe(Path(source["local_path"]), self.settings)["audio"]:
                raise ValueError("This video has no audio. Import the merged video with its audio track first")
            self.repository.source_status(source_id, "transcribing")
            transcript, path = TranscriptionService(self.settings).transcribe(source, progress)
            self.repository.source_status(source_id, "analyzed" if source["status"] == "analyzed" else "transcribed",
                                          transcript_path=str(path))
            return transcript
        except Exception:
            self.repository.source_status(source_id, "failed", error="Local transcription failed; check the source audio and model availability, then retry.")
            raise

    def analyze(self, source_id, options, allow_api=False, progress=print, confirm_batch=False, model_override=None):
        try:
            transcript = self.transcribe(source_id, progress)
            self.repository.source_status(source_id, "analyzing")
            source = self.repository.source(source_id)
            feedback = self.repository.feedback_summary(options.modes, source["channel"])
            service = HighlightService(settings_for_model(self.settings, model_override))
            service.editorial_context = {"feedback_counts": feedback} if feedback else {}
            if options.use_audio_analysis:
                service.editorial_context["local_audio"] = audio_summary(AudioAnalysisService(self.settings).analyze(source, progress), transcript)
            candidates = service.detect(transcript, options, allow_api, progress, confirm_batch=confirm_batch)
            self.repository.save_candidates(source_id, candidates, options, PROMPT_VERSION)
            self.repository.source_status(source_id, "analyzed")
            intervals = {(clip.start, clip.end) for clip in candidates}
            result = [clip for clip in self.repository.clips(source_id) if (clip["start"], clip["end"]) in intervals]
            if any(not duration_valid(clip["start"], clip["end"], options, source["duration"]) for clip in result):
                raise ValueError("Persisted candidate failed final duration validation")
            self.repository.record_analysis(source_id, service.last_report, [clip["id"] for clip in result])
            return result
        except Exception:
            # Do not persist SDK exception strings: they may contain request data or signed URLs.
            self.repository.source_status(source_id, "failed", error="Processing failed; retry from the app or CLI. Completed caches are preserved.")
            raise

    def render_clip(self, clip_id, cpu=False, progress=print):
        clip = self.repository.clip(clip_id)
        if clip["approval"] != "selected":
            raise ValueError("Select a clip before rendering: python -m auto_clip decide CLIP_ID selected")
        source = self.repository.source(clip["source_id"])
        if clip["origin"] == "ai":
            policy = SelectionOptions.model_validate_json(clip["selection_options"])
            if not duration_valid(clip["start"], clip["end"], policy, source["duration"]):
                raise ValueError("AI clip no longer complies with its saved duration policy; re-analyze before rendering")
        settings = self.settings
        editor = self.repository.editor_settings(clip_id)
        transcript = None
        transcript_digest = None
        if editor.captions.enabled:
            if not source["transcript_path"]:
                raise ValueError("Transcribe this source before enabling captions")
            transcript_path = Path(source["transcript_path"])
            transcript = Transcript.model_validate_json(transcript_path.read_text(encoding="utf-8"))
            transcript_digest = file_hash(transcript_path)
        watermark_digest = file_hash(Path(editor.watermark.path).expanduser().resolve(strict=True)) if editor.watermark.path else None
        key = cache_key([source["id"], clip["start"], clip["end"], settings.width,
                         settings.height, settings.fps, "composition-v2", editor.model_dump(),
                         watermark_digest, transcript_digest])
        output = settings.data_dir / "rendered" / f"{key}.mp4"
        if output.exists() and clip["render_key"] == key and clip["render_status"] == "rendered":
            probe(output, settings)
            progress("Using cached render")
            return output
        self.repository.render_status(clip_id, "rendering")
        try:
            result = render(Path(source["local_path"]), output, clip["start"], clip["end"], settings, progress, cpu,
                            editor=editor, transcript=transcript)
            self.repository.render_status(clip_id, "rendered", str(result), key)
            return result
        except Exception:
            self.repository.render_status(clip_id, "failed")
            raise
