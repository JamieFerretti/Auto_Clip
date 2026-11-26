from pathlib import Path
from decimal import Decimal
import os

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

# Only non-secret production preferences may override environment configuration.
PREFERENCE_FIELDS = {"openai_model", "whisper_model", "device", "daily_api_limit_usd", "api_retry_attempts",
                     "max_api_requests", "max_output_tokens", "max_transcript_chars"}


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    data_dir: Path = Path("data")
    input_dir: Path = Path("input_videos")
    openai_api_key: str = Field(default="", repr=False, exclude=True)
    openai_model: str = "gpt-4o-mini"
    whisper_model: str = "small"
    device: str = Field(default="auto", pattern="^(auto|cuda|cpu)$")
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    width: int = Field(default=1080, ge=2)
    height: int = Field(default=1920, ge=2)
    fps: int = Field(default=30, ge=1, le=120)
    max_api_requests: int = Field(default=8, ge=1, le=100)
    max_transcript_chars: int = Field(default=24000, ge=1000)
    max_output_tokens: int = Field(default=6000, ge=1000)
    daily_api_limit_usd: Decimal = Field(default=Decimal("0.50"), ge=0, allow_inf_nan=False)
    expensive_batch_usd: Decimal = Field(default=Decimal("0.10"), ge=0, allow_inf_nan=False)
    api_retry_attempts: int = Field(default=3, ge=1, le=3)
    api_budget_timezone: str = "America/Toronto"
    api_input_usd_per_million: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    api_cached_input_usd_per_million: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    api_output_usd_per_million: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_import_gb: float = Field(default=10, gt=0)
    min_free_gb: float = Field(default=2, ge=0)

    @classmethod
    def load(cls):
        load_dotenv()
        names = {
            "data_dir": "DATA_DIR", "openai_api_key": "OPENAI_API_KEY",
            "input_dir": "INPUT_VIDEOS_DIR",
            "openai_model": "OPENAI_MODEL", "whisper_model": "WHISPER_MODEL",
            "device": "DEVICE", "ffmpeg": "FFMPEG_PATH", "ffprobe": "FFPROBE_PATH",
            "width": "VIDEO_OUTPUT_WIDTH", "height": "VIDEO_OUTPUT_HEIGHT",
            "fps": "VIDEO_OUTPUT_FPS", "max_api_requests": "MAX_API_REQUESTS",
            "max_transcript_chars": "MAX_TRANSCRIPT_CHARS",
            "max_output_tokens": "MAX_OUTPUT_TOKENS", "max_import_gb": "MAX_IMPORT_GB",
            "min_free_gb": "MIN_FREE_GB",
            "daily_api_limit_usd": "DAILY_API_LIMIT_USD", "expensive_batch_usd": "EXPENSIVE_BATCH_USD",
            "api_retry_attempts": "API_RETRY_ATTEMPTS", "api_budget_timezone": "API_BUDGET_TIMEZONE",
            "api_input_usd_per_million": "API_INPUT_USD_PER_MILLION",
            "api_cached_input_usd_per_million": "API_CACHED_INPUT_USD_PER_MILLION",
            "api_output_usd_per_million": "API_OUTPUT_USD_PER_MILLION",
        }
        values = {key: os.environ[value] for key, value in names.items() if os.getenv(value)}
        tools_dir = Path(__file__).resolve().parents[1] / ".tools"
        for key in ("ffmpeg", "ffprobe"):
            if (key not in values or values[key] in (key, key + ".exe")) and tools_dir.exists():
                matches = sorted(tools_dir.glob(f"*/bin/{key}.exe"))
                if matches:
                    values[key] = str(matches[-1])
        return cls(**values)

    def prepare(self):
        self.data_dir = self.data_dir.resolve()
        self.input_dir = self.input_dir.resolve()
        self.input_dir.mkdir(parents=True, exist_ok=True)
        for name in ("sources", "transcripts", "analysis", "rendered", "previews"):
            (self.data_dir / name).mkdir(parents=True, exist_ok=True)
