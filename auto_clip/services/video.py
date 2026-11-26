import json
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile

from auto_clip.files import require_space
from auto_clip.framing import EditorSettings, NORMALIZE, composition_graph, rectangles


def probe(path: Path, settings):
    try:
        result = subprocess.run([settings.ffprobe, "-v", "error", "-show_format", "-show_streams",
                                 "-of", "json", str(path.resolve())], capture_output=True, text=True,
                                timeout=60, check=True)
        data = json.loads(result.stdout)
        video = next(stream for stream in data["streams"] if stream["codec_type"] == "video")
        duration = float(data["format"].get("duration") or video.get("duration") or 0)
        if not 0 < duration < 7 * 24 * 3600 or int(video["width"]) < 2 or int(video["height"]) < 2:
            raise ValueError("Invalid duration or video dimensions")
        from fractions import Fraction
        sar = float(Fraction(video.get("sample_aspect_ratio", "1:1").replace(":", "/"))) if video.get("sample_aspect_ratio") not in (None, "N/A", "0:1") else 1
        dw, dh = int(video["width"]), int(video["height"])
        rotation = next((int(side.get("rotation", 0)) for side in video.get("side_data_list", []) if "rotation" in side), 0)
        if abs(rotation) % 180 == 90:
            dw, dh, sar = dh, dw, 1 / sar
        dw, dh = int(dw * sar // 2 * 2), int(dh // 2 * 2)
        return {"duration": duration, "width": int(video["width"]), "height": int(video["height"]),
                "display_width": dw, "display_height": dh,
                "codec": video.get("codec_name"), "pixel_format": video.get("pix_fmt"),
                "fps": video.get("avg_frame_rate"),
                "audio": any(s["codec_type"] == "audio" for s in data["streams"])}
    except FileNotFoundError as exc:
        raise ValueError("FFprobe is missing; install FFmpeg or configure FFPROBE_PATH") from exc
    except (subprocess.SubprocessError, KeyError, StopIteration, json.JSONDecodeError) as exc:
        raise ValueError("FFprobe could not read a valid video stream") from exc


@contextmanager
def composition_assets(editor, transcript, start, end, settings):
    """Stage assets using fixed filenames so filter syntax never contains user paths."""
    with tempfile.TemporaryDirectory(prefix="auto-clip-") as directory:
        directory = Path(directory)
        inputs = []
        if editor.captions.enabled:
            if transcript is None:
                raise ValueError("Transcribe this source before enabling automatic captions")
            from auto_clip.services.captions import caption_ass
            (directory / "captions.ass").write_text(caption_ass(transcript, start, end,
                editor.captions, settings.width, settings.height), encoding="utf-8")
        if editor.watermark.path:
            from PIL import Image
            path = Path(editor.watermark.path).expanduser().resolve(strict=True)
            with Image.open(path) as image:
                image.convert("RGBA").save(directory / "watermark.png")
            inputs = ["-i", str(directory / "watermark.png")]
        yield directory, inputs


def render(source: Path, output: Path, start: float, end: float, settings, progress=print, cpu=False,
           editor=None, transcript=None):
    editor = editor or EditorSettings()
    info = probe(source, settings)
    if not 0 <= start < end <= info["duration"] + 0.05:
        raise ValueError("Clip timestamps are outside the source duration")
    if settings.width % 2 or settings.height % 2:
        raise ValueError("H.264 output dimensions must be even")
    output.parent.mkdir(parents=True, exist_ok=True)
    require_space(output.parent, int((end - start) * 3_000_000), settings.min_free_gb)
    filters = composition_graph(editor, info, settings.width, settings.height, editor.captions.enabled)
    fd, temp_name = tempfile.mkstemp(dir=output.parent, suffix=".mp4")
    import os
    os.close(fd)
    temporary = Path(temp_name)
    try:
        with composition_assets(editor, transcript, start, end, settings) as (directory, inputs):
            for encoder in (["libx264"] if cpu else ["h264_nvenc", "libx264"]):
                progress(f"Rendering with {encoder}")
                args = [settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-ss", str(start), "-i", str(source.resolve())] + inputs + ["-t", str(end - start),
                        "-filter_complex", filters, "-map", "[outv]", "-map", "0:a:0?", "-r", str(settings.fps),
                        "-c:v", encoder, "-pix_fmt", "yuv420p"]
                args += ["-preset", "p4", "-cq", "23"] if encoder == "h264_nvenc" else ["-preset", "veryfast", "-crf", "23"]
                args += ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "192k",
                         "-ac", "2", "-ar", "48000", "-movflags", "+faststart",
                         "-progress", "pipe:1", "-nostats", str(temporary)]
                try:
                    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as errors:
                        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors,
                                              text=True, encoding="utf-8", errors="replace", cwd=directory) as process:
                            last = -10
                            for line in process.stdout:
                                if line.startswith("out_time_us="):
                                    try:
                                        percent = min(100, max(0, int(float(line.split("=", 1)[1]) / 10000 / (end-start))))
                                        if percent >= last + 10:
                                            progress(f"Render progress: {percent}%")
                                            last = percent
                                    except ValueError:
                                        pass
                            code = process.wait()
                        if code:
                            if encoder == "h264_nvenc":
                                progress("NVENC unavailable; retrying with CPU encoding")
                                continue
                            errors.seek(0)
                            raise ValueError("FFmpeg rendering failed: " + errors.read()[-2000:])
                    result = probe(temporary, settings)
                    if (result["width"], result["height"]) != (settings.width, settings.height):
                        raise ValueError("Rendered dimensions do not match requested output")
                    if (result["codec"] != "h264" or result["pixel_format"] != "yuv420p"
                            or abs(result["duration"] - (end-start)) > max(0.25, 2/settings.fps)
                            or (info["audio"] and not result["audio"])):
                        raise ValueError("Rendered output failed codec, duration, or audio validation")
                    temporary.replace(output)
                    progress("Render complete: 100%")
                    return output
                except FileNotFoundError as exc:
                    raise ValueError("FFmpeg is missing; install it or configure FFMPEG_PATH") from exc
    finally:
        temporary.unlink(missing_ok=True)


def preview(source, start, end, settings, editor=None, transcript=None, offset=0):
    """PNG at full output resolution, through the exact final composition graph."""
    editor = editor or EditorSettings()
    info = probe(source, settings)
    if not 0 <= start < end <= info["duration"] + 0.05 or not 0 <= offset < end-start:
        raise ValueError("Preview timestamp is outside the clip")
    graph = composition_graph(editor, info, settings.width, settings.height, editor.captions.enabled)
    with composition_assets(editor, transcript, start, end, settings) as (directory, inputs):
        command = [settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", str(start),
                   "-i", str(source.resolve())] + inputs + ["-filter_complex", graph, "-map", "[outv]",
                   "-ss", str(offset), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"]
        result = subprocess.run(command, capture_output=True, timeout=120, cwd=directory)
        if result.returncode or not result.stdout:
            raise ValueError("FFmpeg preview failed: " + result.stderr.decode(errors="replace")[-1500:])
        return result.stdout


def source_preview(source, timestamp, settings, editor, draw_boxes=True):
    info = probe(source, settings)
    boxes = rectangles(editor.framing, info, settings.width, settings.height) if draw_boxes else []
    filters = NORMALIZE
    for index, (_, (x, y, w, h), _) in enumerate(boxes):
        color = "lime" if index == 0 else "cyan"
        filters += f",drawbox=x={x}:y={y}:w={w}:h={h}:color={color}:t=3"
    result = subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
        "-ss", str(timestamp), "-i", str(source.resolve()), "-vf", filters,
        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
        capture_output=True, timeout=60)
    if result.returncode or not result.stdout:
        raise ValueError("Could not extract source frame")
    return result.stdout
