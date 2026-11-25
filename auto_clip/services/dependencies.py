import importlib.metadata
import subprocess
import sys


def report(settings):
    result = {"python": sys.version.split()[0], "python_compatible": sys.version_info >= (3, 11)}
    for name, executable in (("ffmpeg", settings.ffmpeg), ("ffprobe", settings.ffprobe),
                             ("nvidia_driver", "nvidia-smi")):
        try:
            args = [executable, "--query-gpu=name,driver_version", "--format=csv,noheader"] if name == "nvidia_driver" else [executable, "-version"]
            run = subprocess.run(args, capture_output=True, text=True, timeout=15, check=True)
            result[name] = run.stdout.splitlines()[0]
        except (OSError, subprocess.SubprocessError):
            result[name] = "unavailable"
    for name in ("pydantic", "openai", "faster-whisper", "ctranslate2", "httpx", "python-dotenv", "streamlit", "Pillow", "yt-dlp", "yt-dlp-ejs"):
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = "missing"
    try:
        import ctranslate2
        result["cuda_devices"] = ctranslate2.get_cuda_device_count()
    except (ImportError, RuntimeError, OSError):
        result["cuda_devices"] = 0
    result["openai_key_configured"] = bool(settings.openai_api_key)
    result["openai_model"] = settings.openai_model
    result["note"] = "GPU driver detection does not prove cuBLAS/cuDNN or NVENC runtime readiness; processing falls back to CPU."
    return result
