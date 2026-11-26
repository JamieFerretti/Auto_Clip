import argparse
import json
from pathlib import Path
import sys

from auto_clip.config import Settings
from auto_clip.models import SelectionOptions, CLIPPING_MODES
from auto_clip.pipeline import Pipeline
from auto_clip.services.dependencies import report
from auto_clip.services.ingestion import IngestionService, source_info


def output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def parser():
    root = argparse.ArgumentParser(prog="Auto_Clip", description="Local, authorized video clipping — Phase 1")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check dependencies, configuration and GPU")
    info = commands.add_parser("source-info", help="Look up YouTube identity without downloading video")
    info.add_argument("url")
    ingest = commands.add_parser("import", help="Import authorized footage")
    location = ingest.add_mutually_exclusive_group(required=True)
    location.add_argument("--file", type=Path)
    location.add_argument("--media-url")
    ingest.add_argument("--youtube-url")
    ingest.add_argument("--authorized", action="store_true", help="I have permission to edit and redistribute this footage")
    analyze = commands.add_parser("analyze", help="Transcribe locally and suggest clips")
    analyze.add_argument("source_id")
    analyze.add_argument("--count", type=int, default=8)
    analyze.add_argument("--min-duration", type=float, default=20)
    analyze.add_argument("--max-duration", type=float, default=60)
    analyze.add_argument("--allow-short-clips", action="store_true")
    analyze.add_argument("--mode", action="append", choices=list(CLIPPING_MODES), help="Repeat to combine editorial modes")
    analyze.add_argument("--instructions", default="", help="Custom editorial preferences")
    analyze.add_argument("--audio-cues", action="store_true", help="Optional cached local volume/word-rate cues; no emotion classification")
    analyze.add_argument("--model", help="Override the model for this run; prices must be known")
    analyze.add_argument("--allow-api", action="store_true", help="Authorize uncached, paid OpenAI requests within configured limits")
    analyze.add_argument("--confirm-expensive-batch", action="store_true", help="Explicitly approve multi-request/expensive analysis within the daily budget")
    commands.add_parser("api-usage", help="Show recorded token usage and estimated API spending")
    transcribe = commands.add_parser("transcribe", help="Transcribe locally for captions without calling OpenAI")
    transcribe.add_argument("source_id")
    commands.add_parser("sources", help="List imported sources and recoverable status")
    clips = commands.add_parser("clips", help="List candidate clips")
    clips.add_argument("--source-id")
    decide = commands.add_parser("decide", help="Select, reject, or restore a candidate")
    decide.add_argument("clip_id")
    decide.add_argument("decision", choices=["selected", "rejected", "generated"])
    render = commands.add_parser("render", help="Render a selected clip using its saved framing and overlay settings")
    render.add_argument("clip_id")
    render.add_argument("--cpu", action="store_true")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        settings = Settings.load()
        if args.command == "doctor":
            result = report(settings)
            output(result)
            return 1 if result["ffmpeg"] == "unavailable" or result["ffprobe"] == "unavailable" or not result["python_compatible"] or any(v == "missing" for v in result.values()) else 0
        if args.command == "source-info":
            output(source_info(args.url))
            return 0
        pipeline = Pipeline(settings)
        settings = pipeline.settings
        repository = pipeline.repository
        if args.command == "api-usage":
            from auto_clip.services.api_budget import UsageLedger, usd
            ledger = UsageLedger(settings)
            summary = ledger.summary()
            output({**summary, "day": ledger.day(), "estimated_today_usd": str(usd(summary["today"])),
                    "reserved_usd": str(usd(summary["held"])), "remaining_usd": str(usd(summary["remaining"]))})
        elif args.command == "import":
            if not args.authorized:
                raise ValueError("Pass --authorized to confirm permission to edit and redistribute this footage")
            metadata = source_info(args.youtube_url) if args.youtube_url else None
            if metadata:
                output(metadata)
            service = IngestionService(settings, repository)
            if args.file:
                source = service.import_local(args.file, args.authorized, args.youtube_url, metadata)
            else:
                source = service.import_direct(args.media_url, args.authorized, args.youtube_url, metadata)
            output(source)
        elif args.command == "sources":
            output(repository.sources())
        elif args.command == "transcribe":
            output(pipeline.transcribe(args.source_id).model_dump())
        elif args.command == "analyze":
            options = SelectionOptions(count=args.count, min_duration=args.min_duration, max_duration=args.max_duration,
                allow_short_clips=args.allow_short_clips, modes=args.mode or ["funny_moments", "streamer_reactions"],
                custom_instructions=args.instructions, use_audio_analysis=args.audio_cues)
            output(pipeline.analyze(args.source_id, options, args.allow_api,
                                   confirm_batch=args.confirm_expensive_batch, model_override=args.model))
        elif args.command == "clips":
            output(repository.clips(args.source_id))
        elif args.command == "decide":
            repository.decide(args.clip_id, args.decision)
            output(repository.clip(args.clip_id))
        elif args.command == "render":
            output({"output": pipeline.render_clip(args.clip_id, args.cpu)})
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Completed caches and records are preserved.", file=sys.stderr)
        return 130
    except Exception as exc:
        # Never print arbitrary API/HTTP exceptions, which can carry secrets or signed URLs.
        if isinstance(exc, (ValueError, FileNotFoundError)):
            print(f"Auto_Clip: {exc}", file=sys.stderr)
        else:
            print(f"Auto_Clip: {type(exc).__name__}; check connectivity, credentials and dependency configuration, then retry.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
