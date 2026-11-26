"""Join finished clips in a visible order without changing their saved edits."""
import os
from pathlib import Path
import subprocess
import tempfile

from auto_clip.files import require_space
from auto_clip.services.video import probe


def concatenate(paths, output, settings, *, cpu=False, progress=print):
    paths = [Path(path).resolve(strict=True) for path in paths]
    output = Path(output).resolve()
    if not paths:
        raise ValueError("Choose at least one rendered clip")
    if output in paths:
        raise ValueError("The combined output must be separate from the input clips")
    if settings.width % 2 or settings.height % 2:
        raise ValueError("H.264 output dimensions must be even")
    infos = [probe(path, settings) for path in paths]
    duration = sum(info["duration"] for info in infos)
    output.parent.mkdir(parents=True, exist_ok=True)
    require_space(output.parent, int(duration * 3_000_000), settings.min_free_gb)
    graph, inputs, labels = [], [], []
    for index, (path, info) in enumerate(zip(paths, infos)):
        inputs += ["-i", str(path)]
        length = info["duration"]
        # Re-encode through one concat graph so NVENC/CPU outputs, old audio
        # formats and silent clips have consistent timestamps and stream layouts.
        graph.append(f"[{index}:v:0]setpts=PTS-STARTPTS,fps={settings.fps},"
            f"scale={settings.width}:{settings.height}:force_original_aspect_ratio=decrease,"
            f"pad={settings.width}:{settings.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"format=yuv420p,tpad=stop_mode=clone:stop_duration=1,trim=duration={length}[v{index}]")
        audio = (f"[{index}:a:0]asetpts=PTS-STARTPTS,aresample=48000,"
                 "aformat=sample_fmts=fltp:channel_layouts=stereo,apad") if info["audio"] else "anullsrc=r=48000:cl=stereo"
        graph.append(f"{audio},atrim=duration={length},asetpts=PTS-STARTPTS[a{index}]")
        labels += [f"[v{index}]", f"[a{index}]"]
    graph.append("".join(labels) + f"concat=n={len(paths)}:v=1:a=1[outv][outa]")
    fd, name = tempfile.mkstemp(dir=output.parent, suffix=".mp4")
    os.close(fd)
    temporary = Path(name)
    try:
        for encoder in (["libx264"] if cpu else ["h264_nvenc", "libx264"]):
            progress(f"Combining {len(paths)} clips with {encoder}")
            args = [settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"] + inputs + [
                "-filter_complex_threads", "1", "-filter_complex", ";".join(graph),
                "-map", "[outv]", "-map", "[outa]", "-c:v", encoder, "-pix_fmt", "yuv420p"]
            args += ["-preset", "p4", "-cq", "23"] if encoder == "h264_nvenc" else ["-preset", "veryfast", "-crf", "23"]
            args += ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(temporary)]
            try:
                with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as errors:
                    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors, text=True,
                                          encoding="utf-8", errors="replace") as process:
                        last = -10
                        for line in process.stdout:
                            if line.startswith("out_time_us="):
                                try:
                                    percent = min(100, max(0, int(float(line.split("=", 1)[1])/10000/duration)))
                                    if percent >= last+10:
                                        progress(f"Combined video: {percent}%")
                                        last = percent
                                except ValueError:
                                    pass
                        code = process.wait()
                    if code:
                        if encoder == "h264_nvenc":
                            progress("NVENC unavailable; retrying with CPU encoding")
                            continue
                        errors.seek(0)
                        raise ValueError("FFmpeg could not combine the clips: " + errors.read()[-1500:])
                info = probe(temporary, settings)
                if ((info["width"], info["height"]) != (settings.width, settings.height)
                        or info["codec"] != "h264" or info["pixel_format"] != "yuv420p" or not info["audio"]
                        or abs(info["duration"]-duration) > max(0.25, len(paths)/settings.fps)):
                    raise ValueError("Combined output failed video, audio or duration validation")
                temporary.replace(output)
                progress("Combined video ready")
                return output
            except FileNotFoundError as exc:
                raise ValueError("FFmpeg is missing; configure FFMPEG_PATH") from exc
    finally:
        temporary.unlink(missing_ok=True)
