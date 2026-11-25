"""Optional local acoustic cues. These are not emotion or humour classifiers."""
import json
import subprocess
import tempfile

import numpy as np

from auto_clip.files import cache_key, write_json
from auto_clip.services.selection import speech_stats

VERSION = "local-rms-v1"
SAMPLE_RATE = 16000


class AudioAnalysisService:
    def __init__(self, settings):
        self.settings = settings

    def path(self, source_id):
        return self.settings.data_dir / "audio_analysis" / f"{cache_key([source_id, VERSION, SAMPLE_RATE])}.json"

    def cached(self, source_id):
        path = self.path(source_id)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def analyze(self, source, progress=print):
        cached = self.cached(source["id"])
        if cached is not None:
            progress("Using cached local audio cues")
            return cached
        progress("Analyzing audio locally (volume, changes and quiet windows; no API calls)…")
        windows = []
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as errors:
            with subprocess.Popen([self.settings.ffmpeg, "-v", "error", "-nostdin", "-i", source["local_path"],
                "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"],
                stdout=subprocess.PIPE, stderr=errors) as process:
                previous = None
                index = 0
                for raw in iter(lambda: process.stdout.read(SAMPLE_RATE*2), b""):
                    values = np.frombuffer(raw[:len(raw)//2*2], dtype="<i2").astype(np.float32)/32768
                    if not len(values):
                        continue
                    rms = float(np.sqrt(np.mean(values*values)))
                    peak = float(np.max(np.abs(values)))
                    db = float(20*np.log10(max(rms, 1e-6)))
                    windows.append({"start": float(index), "end": min(float(index)+len(values)/SAMPLE_RATE, source["duration"]),
                        "rms": round(rms, 6), "peak": round(peak, 6), "db": round(db, 2),
                        "change_db": round(db-previous, 2) if previous is not None else 0, "quiet": rms < 0.005})
                    previous = db
                    index += 1
                    if index % 120 == 0:
                        progress(f"Local audio: {min(100, int(index/source['duration']*100))}%")
                if process.wait():
                    raise ValueError("FFmpeg could not analyze source audio")
        result = {"version": VERSION, "source_id": source["id"], "windows": windows,
                  "laughter_detection": "unavailable", "shouting_detection": "unavailable"}
        write_json(self.path(source["id"]), result)
        return result


def audio_summary(analysis, transcript):
    windows = [window for window in analysis["windows"] if window["end"] > window["start"]]
    if not windows:
        return {"cues": [], "limitations": "No valid audio windows"}
    threshold = float(np.percentile([window["rms"] for window in windows], 90))
    words = sorted((word for segment in transcript.segments for word in segment.words), key=lambda word: word.start)
    counts = [0]*len(windows)
    for word in words:
        index = min(len(windows)-1, max(0, int(word.start)))
        counts[index] += 1
    candidates = []
    for index, window in enumerate(windows):
        signals = []
        if window["rms"] >= threshold and window["rms"] > 0.01:
            signals.append("relative_volume_peak")
        if abs(window["change_db"]) >= 8:
            signals.append("sudden_volume_change")
        if counts[index] >= 4:
            signals.append("rapid_word_activity")
        if signals:
            candidates.append((abs(window["change_db"])+window["rms"]*20+counts[index],
                {"start": window["start"], "end": window["end"], "signals": signals,
                 "rms": window["rms"], "change_db": window["change_db"], "words": counts[index]}))
    cues = [value for _, value in sorted(candidates, key=lambda item: item[0], reverse=True)[:32]]
    cues.sort(key=lambda cue: cue["start"])
    speech = speech_stats(transcript, 0, transcript.duration)
    return {"cues": cues, "quiet_fraction": sum(window["quiet"] for window in windows)/len(windows),
        "speech_fraction": round(speech["speech_fraction"], 3), "longest_speech_gap": round(speech["longest_silence"], 3),
        "speech_activity_source": "Whisper VAD-filtered word timestamps; not an independent acoustic speaker detector",
        "laughter": "unknown", "shouting": "unknown", "emotion": "unknown",
        "limitations": "Local intensity and word-rate cues only. Peaks may be explosions, music or cutscenes, not entertaining reactions. No reliable laughter, shouting, speaker or emotion classification is available."}
