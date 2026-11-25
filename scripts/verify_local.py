"""Optional real-speech smoke test. No paid APIs; model weights may download."""
import argparse
import json
from pathlib import Path
import subprocess

from auto_clip.config import Settings
from auto_clip.pipeline import Pipeline
from auto_clip.services.ingestion import IngestionService
from auto_clip.services.transcription import TranscriptionService
from auto_clip.services.video import render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="Authorized speech audio fixture")
    parser.add_argument("--model", default="tiny")
    args = parser.parse_args()
    settings = Settings.load()
    settings.whisper_model = args.model
    pipeline = Pipeline(settings)
    directory = settings.data_dir / "smoke"
    directory.mkdir(exist_ok=True)
    video = directory / "speech_fixture.mp4"
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-i", str(args.audio.resolve(strict=True)),
        "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
    source = IngestionService(settings, pipeline.repository).import_local(video, authorized=True)
    transcript, path = TranscriptionService(settings).transcribe(source)
    assert any(segment.words for segment in transcript.segments), "Expected word timestamps"
    output = render(Path(source["local_path"]), directory / "verified_vertical.mp4", 0,
                    min(5, source["duration"]), settings)
    summary = {"source_id": source["id"], "transcript": str(path), "output": str(output),
               "text": " ".join(segment.text.strip() for segment in transcript.segments),
               "words": sum(len(segment.words) for segment in transcript.segments)}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
