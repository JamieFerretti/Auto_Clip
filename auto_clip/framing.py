"""Shared source geometry and FFmpeg composition for previews and final renders."""
from typing import Literal

from pydantic import Field

from auto_clip.models import StrictModel


class CropRegion(StrictModel):
    # Normalized source coordinates keep creator presets resolution independent.
    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.5, ge=0, le=1)
    width: float = Field(default=1.0, gt=0, le=1)
    height: float = Field(default=1.0, gt=0, le=1)
    zoom: float = Field(default=1.0, ge=1, le=10)


class Framing(StrictModel):
    mode: Literal["center", "manual", "facecam_gameplay"] = "center"
    facecam_ratio: float = Field(default=0.3, ge=0.1, le=0.9)
    manual: CropRegion = Field(default_factory=CropRegion)
    facecam: CropRegion = Field(default_factory=lambda: CropRegion(x=0.15, y=0.15, width=0.3, height=0.3))
    gameplay: CropRegion = Field(default_factory=CropRegion)


class Captions(StrictModel):
    enabled: bool = False
    x: float = Field(default=0.5, ge=0.1, le=0.9)
    y: float = Field(default=0.8, ge=0.05, le=0.95)
    font_size: int = Field(default=60, ge=12, le=150)


class Watermark(StrictModel):
    path: str = ""
    x: float = Field(default=0.95, ge=0, le=1)
    y: float = Field(default=0.05, ge=0, le=1)
    width: float = Field(default=0.15, ge=0.02, le=0.5)
    opacity: float = Field(default=1.0, ge=0, le=1)


class EditorSettings(StrictModel):
    framing: Framing = Field(default_factory=Framing)
    captions: Captions = Field(default_factory=Captions)
    watermark: Watermark = Field(default_factory=Watermark)


def panel_heights(height, ratio):
    top = max(2, min(height - 2, round(height * ratio / 2) * 2))
    return top, height - top


def crop_rectangle(region, source_width, source_height, target_width, target_height):
    """Return the actual even-pixel crop, including aspect fit, zoom and edge clamp."""
    width = source_width * region.width / region.zoom
    height = source_height * region.height / region.zoom
    aspect = target_width / target_height
    if width / height > aspect:
        width = height * aspect
    else:
        height = width / aspect
    width, height = int(width // 2 * 2), int(height // 2 * 2)
    if width < 2 or height < 2:
        raise ValueError("Crop is smaller than two source pixels; enlarge the region or reduce zoom")
    x = int(max(0, min(source_width - width, source_width * region.x - width / 2)) // 2 * 2)
    y = int(max(0, min(source_height - height, source_height * region.y - height / 2)) // 2 * 2)
    return x, y, width, height


NORMALIZE = "scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1"


def rectangles(framing, info, width, height):
    sw, sh = info["display_width"], info["display_height"]
    if framing.mode == "facecam_gameplay":
        top, bottom = panel_heights(height, framing.facecam_ratio)
        return [("Facecam", crop_rectangle(framing.facecam, sw, sh, width, top), top),
                ("Gameplay", crop_rectangle(framing.gameplay, sw, sh, width, bottom), bottom)]
    region = framing.manual if framing.mode == "manual" else CropRegion()
    return [("Crop", crop_rectangle(region, sw, sh, width, height), height)]


def composition_graph(editor, info, width, height, captions=False):
    """Used unchanged for both PNG previews and H.264 rendering."""
    crops = rectangles(editor.framing, info, width, height)
    graph = [f"[0:v:0]{NORMALIZE},setpts=PTS-STARTPTS[normalized]"]
    if editor.framing.mode == "facecam_gameplay":
        graph.append("[normalized]split=2[region0][region1]")
        for index, (_, (x, y, w, h), panel_height) in enumerate(crops):
            graph.append(f"[region{index}]crop={w}:{h}:{x}:{y},scale={width}:{panel_height}:flags=lanczos,setsar=1[panel{index}]")
        graph.append("[panel0][panel1]vstack=inputs=2[composed]")
    else:
        _, (x, y, w, h), _ = crops[0]
        graph.append(f"[normalized]crop={w}:{h}:{x}:{y},scale={width}:{height}:flags=lanczos,setsar=1[composed]")
    current = "composed"
    if captions:
        # Captions are generated in clip-relative time and staged in the working directory.
        graph.append(f"[{current}]subtitles=filename=captions.ass[captioned]")
        current = "captioned"
    if editor.watermark.path:
        mark = editor.watermark
        mark_width = max(2, round(width * mark.width / 2) * 2)
        graph.append(f"[1:v:0]scale={mark_width}:-1,format=rgba,colorchannelmixer=aa={mark.opacity}[mark]")
        graph.append(f"[{current}][mark]overlay=x=(W-w)*{mark.x}:y=(H-h)*{mark.y}:eof_action=repeat[watermarked]")
        current = "watermarked"
    graph.append(f"[{current}]format=yuv420p[outv]")
    return ";".join(graph)
