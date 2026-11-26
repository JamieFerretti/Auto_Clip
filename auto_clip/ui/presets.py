"""Small local presets backed by the existing SQLite repository."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from auto_clip.framing import Watermark, Captions

CAPTION_PRESETS = {
    "Classic": Captions(enabled=True),
    "Large hook": Captions(enabled=True, font_size=84, y=0.7),
    "Compact lower": Captions(enabled=True, font_size=46, y=0.86),
}


def initialize_presets(pipeline):
    repo = pipeline.repository
    if repo.preference("branding_presets") is not None:
        return
    directory = pipeline.settings.data_dir / "branding"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "prime-clips.png"
    image = Image.new("RGBA", (420, 84), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 44)
    except OSError:
        font = ImageFont.load_default(size=40)
    draw.rounded_rectangle((0, 5, 65, 79), radius=16, fill="#9587ef")
    draw.polygon([(23, 22), (23, 63), (49, 42)], fill="white")
    draw.text((82, 10), "Prime Clips", font=font, fill="white", stroke_width=1, stroke_fill="#171820")
    image.save(path)
    mark = Watermark(path=str(path.resolve()), x=0.95, y=0.03, width=0.25, opacity=0.9)
    repo.set_preference("branding_presets", {"Prime Clips": mark.model_dump()})
    if repo.preference("default_branding") is None:
        repo.set_preference("default_branding", mark.model_dump())


def branding_presets(repo):
    return {name: Watermark.model_validate(value) for name, value in repo.preference("branding_presets", {}).items()}
