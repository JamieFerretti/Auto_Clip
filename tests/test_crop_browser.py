"""Opt-in real-browser test: AUTO_CLIP_BROWSER_TESTS=1 python -m pytest tests/test_crop_browser.py."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from auto_clip.framing import crop_rectangle
from auto_clip.pipeline import Pipeline
from auto_clip.services.ingestion import IngestionService
from test_framing import quadrant_video
from test_video_integration import media_settings

pytestmark = pytest.mark.skipif(os.getenv("AUTO_CLIP_BROWSER_TESTS") != "1", reason="Opt-in browser test; install requirements-dev.txt")


@pytest.fixture
def live_editor(media_settings, quadrant_video, candidate, tmp_path):
    pipeline = Pipeline(media_settings)
    source = IngestionService(media_settings, pipeline.repository).import_local(quadrant_video, True)
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1})])
    clip = pipeline.repository.clips()[0]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "DATA_DIR": str(media_settings.data_dir), "INPUT_VIDEOS_DIR": str(media_settings.input_dir),
           "OPENAI_API_KEY": "", "FFMPEG_PATH": media_settings.ffmpeg, "FFPROBE_PATH": media_settings.ffprobe}
    url = f"http://127.0.0.1:{port}"
    with (tmp_path / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(root / "app.py"),
            "--server.address", "127.0.0.1", "--server.port", str(port), "--browser.gatherUsageStats", "false"],
            cwd=root, env=env, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            for _ in range(150):
                try:
                    with urlopen(url+"/_stcore/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    if process.poll() is not None:
                        pytest.fail("Test Streamlit server did not start")
                    time.sleep(0.1)
            else:
                pytest.fail("Test server health timeout")
            yield url, pipeline, clip, tmp_path
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def test_drag_resize_save_and_independent_split_regions(live_editor):
    playwright = pytest.importorskip("playwright.sync_api")
    url, pipeline, clip, folder = live_editor
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            mode = page.get_by_test_id("stSelectbox").filter(has_text="Framing mode").get_by_role("combobox")
            mode.wait_for(timeout=20000)
            mode.click()
            mode.press("ArrowDown")
            mode.press("Enter")
            box = page.locator('[data-crop-id="manual"]')
            box.wait_for(timeout=15000)
            box.scroll_into_view_if_needed()
            before = box.bounding_box()
            # Move horizontally; a full-height crop cannot move vertically.
            page.mouse.move(before["x"]+before["width"]/2, before["y"]+before["height"]/2)
            page.mouse.down()
            page.mouse.move(before["x"]+before["width"]/2+45, before["y"]+before["height"]/2, steps=8)
            page.mouse.up()
            # Wait for the Python rerun to update slider controls and the preview.
            page.wait_for_timeout(900)
            moved = box.bounding_box()
            assert moved["x"] > before["x"]+25
            assert abs(moved["width"]-before["width"]) < 3
            handle = box.locator('.se')
            point = handle.bounding_box()
            page.mouse.move(point["x"]+point["width"]/2, point["y"]+point["height"]/2)
            page.mouse.down()
            page.mouse.move(point["x"]-25, point["y"]-50, steps=8)
            page.mouse.up()
            page.wait_for_timeout(900)
            resized = box.bounding_box()
            assert resized["width"] < moved["width"]-10
            assert resized["height"] < moved["height"]-10
            page.get_by_role("button", name="Save Changes", exact=True).click()
            page.get_by_text("Saved. Changed settings", exact=False).wait_for()
            saved = pipeline.repository.editor_settings(clip["id"])
            assert saved.framing.mode == "manual" and saved.framing.manual.x > 0.5
            sw, sh = 640, 360
            x, y, w, h = crop_rectangle(saved.framing.manual, sw, sh, 1080, 1920)
            stage = page.locator('.crop-stage').bounding_box()
            actual = box.bounding_box()
            assert abs(actual["width"]/stage["width"]-w/sw) < 0.005
            assert abs(actual["height"]/stage["height"]-h/sh) < 0.005
            # The rendered MP4 uses the geometry represented by the visible saved box.
            from auto_clip.services.video import preview
            from test_framing import image_array, rendered_frame
            import numpy as np
            source = pipeline.repository.source(clip["source_id"])
            predicted = image_array(preview(Path(source["local_path"]), 0, 1, pipeline.settings, editor=saved))
            pipeline.repository.decide(clip["id"], "selected")
            output = pipeline.render_clip(clip["id"], cpu=True)
            assert np.abs(predicted-rendered_frame(output, pipeline.settings)).mean() < 2
            page.reload()
            box.wait_for()
            box.scroll_into_view_if_needed()
            assert abs(box.bounding_box()["width"]-actual["width"]) < 3
            # Switch to two-region mode and verify editing one leaves the other unchanged.
            mode.click()
            mode.press("ArrowDown")
            mode.press("Enter")
            face = page.locator('[data-crop-id="facecam"]')
            game = page.locator('[data-crop-id="gameplay"]')
            face.wait_for()
            page.get_by_role("button", name="Gameplay", exact=True).click()
            game.scroll_into_view_if_needed()
            face_before, game_before = face.bounding_box(), game.bounding_box()
            page.mouse.move(game_before["x"]+game_before["width"]/2, game_before["y"]+game_before["height"]/2)
            page.mouse.down()
            page.mouse.move(game_before["x"]+game_before["width"]/2+30, game_before["y"]+game_before["height"]/2, steps=8)
            page.mouse.up()
            page.wait_for_timeout(900)
            assert abs(face.bounding_box()["x"]-face_before["x"]) < 2
            assert game.bounding_box()["x"] > game_before["x"]+15
            assert "active" in game.get_attribute("class")
            page.locator('.crop-editor').screenshot(path=str(folder / "crop-editor.png"))
            assert not errors
        finally:
            page.screenshot(path=str(folder / "browser-last-frame.png"), full_page=True)
            (folder / "browser-last-frame.html").write_text(page.content(), encoding="utf-8")
            browser.close()
