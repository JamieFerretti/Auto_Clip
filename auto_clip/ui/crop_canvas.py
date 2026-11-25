"""Dependency-free browser crop controls using Streamlit's bidirectional component."""
import base64
from pathlib import Path

import streamlit as st
from pydantic import Field
from typing import Literal

from auto_clip.files import cache_key
from auto_clip.framing import CropRegion, rectangles
from auto_clip.models import StrictModel

HTML = '''<div class="crop-editor">
  <div class="crop-toolbar" role="toolbar" aria-label="Choose crop region"></div>
  <div class="crop-stage"><img draggable="false" /></div>
  <p class="crop-hint" aria-live="polite"></p>
</div>'''
CSS = '''
.crop-editor { width:100%; font-family:var(--st-font); color:var(--st-text-color); }
.crop-stage { position:relative; width:100%; line-height:0; touch-action:none; user-select:none; }
.crop-stage img { width:100%; height:auto; display:block; pointer-events:none; border-radius:4px; }
.crop-box { position:absolute; box-sizing:border-box; border:2px dashed var(--crop-color); pointer-events:none; z-index:1; }
.crop-box.active { border-style:solid; pointer-events:auto; cursor:move; z-index:2; box-shadow:0 0 0 1px #0008; }
.crop-label { position:absolute; top:0; left:0; padding:3px 6px; line-height:1.2; color:#111; background:var(--crop-color); font-size:12px; font-weight:bold; pointer-events:none; }
.crop-handle { position:absolute; width:14px; height:14px; background:var(--crop-color); border:1px solid #111; box-sizing:border-box; display:none; }
.active .crop-handle { display:block; }
.nw { left:-7px; top:-7px; cursor:nwse-resize; } .ne { right:-7px; top:-7px; cursor:nesw-resize; }
.sw { left:-7px; bottom:-7px; cursor:nesw-resize; } .se { right:-7px; bottom:-7px; cursor:nwse-resize; }
.crop-toolbar { display:flex; gap:8px; margin-bottom:10px; }
.crop-toolbar button { border:1px solid #888; border-radius:6px; padding:6px 12px; background:var(--st-background-color); color:inherit; cursor:pointer; }
.crop-toolbar button[aria-pressed="true"] { border:2px solid var(--st-primary-color); font-weight:bold; }
.crop-hint { font-size:13px; line-height:1.4; margin-top:10px; }
'''
_component = st.components.v2.component("auto_clip.crop_canvas", html=HTML, css=CSS,
    js=Path(__file__).with_suffix(".js").read_text(encoding="utf-8"))


class BoxEdit(StrictModel):
    revision: str
    region: Literal["manual", "facecam", "gameplay"]
    operation: Literal["move", "resize"]
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    width: float = Field(ge=2)
    height: float = Field(ge=2)


def apply_box_edit(framing, info, output_width, output_height, payload, revision):
    edit = BoxEdit.model_validate(payload)
    if edit.revision != revision:
        return None  # Ignore an event from an earlier frame, preset or layout.
    allowed = {"facecam", "gameplay"} if framing.mode == "facecam_gameplay" else {"manual"} if framing.mode == "manual" else set()
    if edit.region not in allowed:
        raise ValueError("This crop region is not active in the current framing mode")
    sw, sh = info["display_width"], info["display_height"]
    if edit.x+edit.width > sw+0.01 or edit.y+edit.height > sh+0.01:
        raise ValueError("Crop boxes must stay inside the source frame")
    if edit.operation == "move":
        # Preserve the original size/zoom: converting already aspect-fitted even
        # pixels back into a bounding box would shrink it on repeated drags.
        region = getattr(framing, edit.region).model_copy(update={
            "x": (edit.x+edit.width/2)/sw, "y": (edit.y+edit.height/2)/sh})
    else:
        region = CropRegion(x=(edit.x+edit.width/2)/sw, y=(edit.y+edit.height/2)/sh,
            width=min(1.0, edit.width/sw), height=min(1.0, edit.height/sh), zoom=1.0)
    changed = framing.model_copy(deep=True)
    setattr(changed, edit.region, region)
    # Check the same geometry that will be used by FFmpeg before updating draft state.
    rectangles(changed, info, output_width, output_height)
    return changed


def crop_canvas(image, editor, info, settings, context, key):
    crops = rectangles(editor.framing, info, settings.width, settings.height)
    names = ["facecam", "gameplay"] if editor.framing.mode == "facecam_gameplay" else ["manual"]
    revision = cache_key([context, editor.framing.model_dump(), info["display_width"], info["display_height"],
                          settings.width, settings.height])
    regions = [{"id": name, "label": label, "x": x, "y": y, "width": width, "height": height,
                "aspect": settings.width/panel_height, "color": "#80ff55" if index == 0 else "#45e5ff"}
               for index, (name, (label, (x, y, width, height), panel_height)) in enumerate(zip(names, crops))]
    result = _component(data={"image": "data:image/png;base64,"+base64.b64encode(image).decode("ascii"),
        "width": info["display_width"], "height": info["display_height"], "revision": revision, "regions": regions},
        key=key, on_edit_change=lambda: None)
    if result.edit is not None:
        return apply_box_edit(editor.framing, info, settings.width, settings.height, result.edit, revision)
    return None
