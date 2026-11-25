import pytest

from auto_clip.framing import CropRegion, Framing, crop_rectangle
from auto_clip.ui.crop_canvas import apply_box_edit

INFO = {"display_width": 640, "display_height": 360}


def test_dragging_preserves_crop_size_and_zoom_without_repeated_shrinkage():
    framing = Framing(mode="manual", manual=CropRegion(x=0.4, y=0.5, zoom=2))
    original = crop_rectangle(framing.manual, 640, 360, 1080, 1920)
    for _ in range(10):
        x, y, width, height = crop_rectangle(framing.manual, 640, 360, 1080, 1920)
        framing = apply_box_edit(framing, INFO, 1080, 1920,
            {"revision": "current", "region": "manual", "operation": "move",
             "x": x+2, "y": y, "width": width, "height": height}, "current")
        assert framing.manual.zoom == 2
        assert crop_rectangle(framing.manual, 640, 360, 1080, 1920)[2:] == original[2:]


def test_resize_changes_only_selected_region_and_uses_render_geometry():
    framing = Framing(mode="facecam_gameplay")
    resized = apply_box_edit(framing, INFO, 1080, 1920,
        {"revision": "current", "region": "facecam", "operation": "resize",
         "x": 100, "y": 40, "width": 300, "height": 160}, "current")
    assert resized.gameplay == framing.gameplay
    assert resized.facecam.zoom == 1
    assert crop_rectangle(resized.facecam, 640, 360, 1080, 576) == (100, 40, 300, 160)


def test_stale_event_is_ignored_and_invalid_input_is_rejected():
    payload = {"revision": "old", "region": "manual", "operation": "move",
               "x": 0, "y": 0, "width": 180, "height": 320}
    assert apply_box_edit(Framing(mode="manual"), INFO, 1080, 1920, payload, "new") is None
    with pytest.raises(ValueError, match="inside"):
        apply_box_edit(Framing(mode="manual"), INFO, 1080, 1920, {**payload, "x": 600}, "old")
    with pytest.raises(ValueError, match="not active"):
        apply_box_edit(Framing(mode="center"), INFO, 1080, 1920, payload, "old")
    with pytest.raises(ValueError):
        apply_box_edit(Framing(mode="manual"), INFO, 1080, 1920, {**payload, "width": float("nan")}, "old")
