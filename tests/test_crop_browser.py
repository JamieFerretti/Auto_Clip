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
    pipeline.repository.save_candidates(source["id"], [candidate.model_copy(update={"start": 0, "end": 1}),
        candidate.model_copy(update={"start": 1, "end": 2, "title": "Second moment"})])
    clip = min(pipeline.repository.clips(), key=lambda value: value["start"])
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
            page.get_by_role("button", name="Editor", exact=True).click(timeout=20000)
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
            page.get_by_text("All changes saved", exact=True).wait_for()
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
            page.get_by_role("button", name="Editor", exact=True).click()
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


def test_manual_split_preset_and_single_player_with_browser_audio(live_editor):
    import numpy as np
    from auto_clip.services.video import preview
    from test_framing import image_array, rendered_frame

    playwright = pytest.importorskip("playwright.sync_api")
    url, pipeline, _, folder = live_editor
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.goto(url)
            page.get_by_role("button", name="Import", exact=True).click(timeout=20000)
            page.get_by_role("button", name="Create clip", exact=True).wait_for(timeout=20000)
            page.get_by_role("button", name="Create clip", exact=True).click()
            page.get_by_text("Framing mode", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert page.locator("video").count() == 0
            mode = page.get_by_test_id("stSelectbox").filter(has_text="Framing mode").get_by_role("combobox")
            mode.click()
            mode.press("ArrowDown")
            mode.press("ArrowDown")
            mode.press("Enter")
            page.locator('[data-crop-id="facecam"]').wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_text("Creator crop presets", exact=True).click()
            page.get_by_role("textbox", name="Creator", exact=True).fill("Browser Creator")
            page.get_by_role("textbox", name="Creator", exact=True).press("Enter")
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("textbox", name="Preset name", exact=True).fill("Split")
            page.get_by_role("textbox", name="Preset name", exact=True).press("Enter")
            page.get_by_role("button", name="Save current crop as preset", exact=True).wait_for(state="visible")
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Save current crop as preset", exact=True).click()
            page.get_by_text("Creator crop preset saved.", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Save Changes", exact=True).click()
            page.get_by_text("All changes saved", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Render Preview", exact=True).click()
            player = page.locator("video")
            player.wait_for(timeout=30000)
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert player.count() == 1
            assert page.locator(".crop-stage").count() == 0
            assert page.get_by_test_id("stImage").count() == 0
            # Reproduce a native player retaining mute/zero volume, then use the
            # actual UI control, rather than unmuting it from the test itself.
            player.evaluate("v => { v.muted = true; v.volume = 0; }")
            page.get_by_text("Player sound is off.", exact=False).wait_for()
            page.get_by_role("button", name="Play with sound", exact=True).click()
            page.wait_for_function("document.querySelector('video').currentTime > 0.2")
            assert player.evaluate("v => v.muted") is False
            assert player.evaluate("v => v.volume") == 1
            # Chrome has decoded audio from the exact MP4 served in the UI.
            assert player.evaluate("v => v.webkitAudioDecodedByteCount") > 0
            # Decoded bytes alone can still represent silence. Check the browser's
            # actual audio signal, while keeping this automated test inaudible.
            signal = player.evaluate("""async v => {
                const ctx = new AudioContext();
                const source = ctx.createMediaElementSource(v);
                const analyser = ctx.createAnalyser();
                const gain = ctx.createGain(); gain.gain.value = 0;
                source.connect(analyser); analyser.connect(gain); gain.connect(ctx.destination);
                await ctx.resume();
                await new Promise(resolve => setTimeout(resolve, 200));
                const samples = new Float32Array(analyser.fftSize);
                analyser.getFloatTimeDomainData(samples);
                const rms = Math.sqrt(samples.reduce((sum, value) => sum + value*value, 0) / samples.length);
                await ctx.close();
                return rms;
            }""")
            assert signal > 0.01
            kept = [clip for clip in pipeline.repository.clips() if clip["approval"] == "selected"]
            assert len(kept) == 1
            clip = kept[0]
            saved = pipeline.repository.editor_settings(clip["id"])
            assert saved.framing.mode == "facecam_gameplay"
            source = pipeline.repository.source(clip["source_id"])
            expected = image_array(preview(Path(source["local_path"]), clip["start"], clip["end"], pipeline.settings, editor=saved))
            assert np.abs(expected-rendered_frame(Path(clip["output_path"]), pipeline.settings)).mean() < 2
            assert pipeline.repository.presets("Browser Creator")["Split"] == saved.framing
            page.reload()
            page.get_by_role("button", name="Editor", exact=True).click(timeout=20000)
            page.locator('[data-crop-id="facecam"]').wait_for()
            page.get_by_text("Creator crop presets", exact=True).click()
            assert page.get_by_role("textbox", name="Creator", exact=True).input_value() == "Browser Creator"
        finally:
            page.screenshot(path=str(folder / "manual-browser-last-frame.png"), full_page=True)
            browser.close()


def test_real_browser_workspaces_draft_guard_and_restore(live_editor):
    playwright = pytest.importorskip("playwright.sync_api")
    url, pipeline, clip, folder = live_editor
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.get_by_role("button", name="New project", exact=True).wait_for(timeout=20000)
            assert page.get_by_text("Framing mode", exact=True).count() == 0
            page.screenshot(path=str(folder / "projects.png"), full_page=True)
            page.get_by_role("button", name="Editor", exact=True).click()
            page.get_by_role("button", name="Save Changes", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert page.get_by_role("button", name="Generate Highlights", exact=True).count() == 0
            mode = page.get_by_test_id("stSelectbox").filter(has_text="Framing mode").get_by_role("combobox")
            mode.click(); mode.press("ArrowDown"); mode.press("Enter")
            page.locator('[data-crop-id="manual"]').wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Next", exact=True).click()
            page.get_by_role("button", name="Save and continue", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Save and continue", exact=True).click()
            page.get_by_role("button", name="Save and continue", exact=True).wait_for(state="hidden")
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert pipeline.repository.editor_settings(clip["id"]).framing.mode == "manual"
            page.get_by_role("button", name="Delete clip", exact=True).click()
            page.get_by_text("Clip moved to Trash.", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert len(pipeline.repository.clips()) == 1
            view = page.get_by_test_id("stSelectbox").filter(has_text="Library filter").get_by_role("combobox")
            view.click(); view.press("ArrowDown"); view.press("ArrowDown"); view.press("Enter")
            page.get_by_role("button", name="Restore clip", exact=True).wait_for()
            page.get_by_role("button", name="Restore clip", exact=True).click()
            page.get_by_text("Clip restored.", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert len(pipeline.repository.clips()) == 2
            page.get_by_role("button", name="Discover", exact=True).click()
            page.get_by_role("button", name="Keep", exact=True).first.wait_for()
            page.screenshot(path=str(folder / "discover.png"), full_page=True)
        finally:
            page.screenshot(path=str(folder / "workspaces-last-frame.png"), full_page=True)
            browser.close()


def test_publish_reorders_and_downloads_one_combined_mp4(live_editor):
    from auto_clip.services.video import probe
    playwright = pytest.importorskip("playwright.sync_api")
    url, pipeline, clip, folder = live_editor
    repo = pipeline.repository
    for candidate in repo.clips(clip["source_id"]):
        repo.decide(candidate["id"], "selected")
        pipeline.render_clip(candidate["id"], cpu=True, progress=lambda _: None)
    repo.set_preference("use_cpu", True)
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            page.goto(url)
            page.get_by_role("button", name="Publish", exact=True).click(timeout=20000)
            page.get_by_role("button", name="Build combined MP4", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="↓", exact=True).first.click()
            playwright.expect(page.get_by_role("checkbox").first).to_have_accessible_name("Second moment")
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Random order", exact=True).click()
            playwright.expect(page.get_by_role("checkbox").first).to_have_accessible_name("An idea")
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Build combined MP4", exact=True).click()
            download_button = page.get_by_role("button", name="Download combined MP4", exact=True)
            download_button.wait_for(timeout=30000)
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            with page.expect_download() as result:
                download_button.click()
            downloaded = folder / result.value.suggested_filename
            result.value.save_as(downloaded)
            info = probe(downloaded, pipeline.settings)
            assert info["audio"] and info["codec"] == "h264"
            assert info["duration"] == pytest.approx(2, abs=0.1)
            assert (info["width"], info["height"]) == (1080, 1920)
            page.screenshot(path=str(folder / "publish-compilation.png"), full_page=True)
        finally:
            browser.close()


def test_homepage_create_delete_and_restore_project(live_editor):
    from test_video_integration import make_video
    playwright = pytest.importorskip("playwright.sync_api")
    url, pipeline, _, folder = live_editor
    make_video(pipeline.settings.input_dir / "new-home.mp4", pipeline.settings)
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.goto(url)
            page.get_by_role("button", name="New project", exact=True).click(timeout=20000)
            name = page.get_by_role("textbox", name="Project name (optional)", exact=True)
            name.fill("New home project")
            name.press("Enter")
            page.get_by_role("tab", name="Input videos folder", exact=True).click()
            page.get_by_text("I have permission to edit and redistribute this file", exact=True).click()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Add selected file to library", exact=True).click()
            page.get_by_text("Ready: New home project", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            created = next(source for source in pipeline.repository.sources() if source["project_name"] == "New home project")
            page.get_by_role("button", name="Delete project", exact=True).first.click()
            page.get_by_role("button", name="Move project to Trash", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert not pipeline.repository.source(created["id"])["project_deleted"]
            page.get_by_role("button", name="Move project to Trash", exact=True).click()
            page.get_by_text("Project moved to Trash.", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            assert pipeline.repository.source(created["id"])["project_deleted"]
            page.get_by_text("Project Trash", exact=True).click()
            page.get_by_role("button", name="Restore project", exact=True).wait_for()
            page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
            page.get_by_role("button", name="Restore project", exact=True).click()
            page.get_by_text("Project restored.", exact=True).wait_for()
            assert not pipeline.repository.source(created["id"])["project_deleted"]
            page.get_by_text("Active projects", exact=True).click()
            page.get_by_text("New home project", exact=True).wait_for()
            page.screenshot(path=str(folder / "home-project-management.png"), full_page=True)
        finally:
            page.screenshot(path=str(folder / "home-project-last-frame.png"), full_page=True)
            browser.close()
