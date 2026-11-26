# Auto_Clip verification — November 24, 2026

Tested on Windows with Python 3.12.1 (installed outside PATH), NVIDIA RTX 4060, driver 617.42. Python 3.11 is the target but was not installed here, so it has not been directly tested.

## Results

- `python -m pytest -q`: 26 tests passed, including actual FFmpeg integration tests.
- `python -m pip check`: no broken requirements.
- PowerShell startup script: successfully displayed diagnostics.
- `python -m compileall -q auto_clip scripts`: passed.
- Real local transcription: tiny Whisper model, 22 timestamped words from the [Whisper JFK speech fixture](https://github.com/openai/whisper/blob/main/tests/jfk.flac).
- CUDA transcription attempt failed with the current runtime setup; the service recovered using CPU int8 inference.
- Actual NVENC rendering succeeded. FFprobe validated 1080 × 1920 H.264/yuv420p output with audio and expected duration.
- CPU rendering and cached-render reuse passed integration tests.
- Real Faster-Whisper audio decoding is covered by the FFmpeg integration test to catch PyAV API incompatibilities.

The downloaded public-domain speech fixture, tiny model weights, source video, and verified vertical MP4 are in ignored `data/` storage. The final sample is `data/smoke/verified_vertical.mp4`. Portable FFmpeg 9.1 is under ignored `.tools/`. Dependencies are installed in `.venv/`.

## Limits

- No OpenAI key is configured. Responses API calls were mocked; no paid API request was made.
- The complete real speech → live AI highlights workflow remains unverified until authorized footage, an API key and explicit paid-call authorization are supplied.
- No YouTube authentication or uploads were attempted. Publishing remains unimplemented; the Streamlit editor was added in the extension described below.
- Transcription quality was checked only with the small English fixture, not long-form user footage.
- The real speech check found an incompatibility between Faster-Whisper 1.2 and installed PyAV 19. Requirements now constrain PyAV below 17; the working environment uses 16.1.0.

## Split-screen editor extension

- Split-screen extension suite at that stage: **35 tests passed**, including Streamlit AppTest interaction flows.
- Real 1080 × 1920 split-screen PNG previews compared against decoded H.264 frames at 30/70 and 45/55 ratios. Mean absolute channel error stayed below 2/255, allowing expected lossy compression.
- Independent facecam pan/zoom, exact panel boundaries, even pixel dimensions, source crop rectangle generation, and source audio presence passed.
- Automatic ASS captions and a PNG watermark were composed after stacking; independent final-output positions and preview/render agreement passed.
- Nonzero clip-start caption timing and ASS control syntax sanitization passed.
- Per-clip persistence, creator preset isolation, settings preservation, render invalidation, and approval clearing passed.
- A forced NVENC encoder failure retried successfully with libx264. A separate synthetic split-screen sample rendered successfully using actual NVENC.
- Streamlit editor save/reset/apply preset/reopen flows passed without application errors.
- A visual preview and sample render are saved in ignored `data/split-screen-demo/`. These use a synthetic test pattern, not creator footage.

YouTube publishing is still absent in this checkout. Caption and watermark composition are now implemented; advanced caption text editing and the broader dashboard remain outstanding. No paid API calls or uploads were made for this extension.

## YouTube URL import extension

- YouTube import extension suite: **43 tests passed**; dependency checks, bytecode compilation and Git ignore verification passed.

## Local caption transcription control

- Added independent pipeline and CLI transcription plus an editor **Transcribe video** button.
- Source audio is checked before model loading; successful transcripts are persisted for all clips of that source.
- Streamlit AppTest verifies enabling captions before transcription keeps a usable framing preview, gates rendering, generates and persists word timestamps through mocked speech inference, reuses the cache, and renders a real captioned MP4 without calling highlight detection.

## Dashboard AI clipping

- AI analysis is now exposed in the app with source selection, count/duration controls, explicit paid-call authorization and cache-only use.
- Tests mock OpenAI and speech inference while using real SQLite persistence, cache validation, FFmpeg rendering and the Streamlit controls. No real API credits were spent.
- Tests cover missing-key/invalid-duration gating, consent before API invocation, automatic rendering of only the current analysis results, cached reruns without paid authorization, skipping rejected clips, partial render failures and SDK error messages that do not expose credentials.
- Repeated candidates now reuse the existing database row ID even when historical ID generation or integer/float timestamp representation differs, preserving decisions and avoiding duplicate-interval foreign key failures.
- The app retains rendered-video playback across UI reruns. Live model access and billing remain unverified until the user explicitly starts analysis.

## API cost safeguards

- Full suite: **69 tests passed**. Dependency checks, bytecode compilation and whitespace checks passed.
- Mocked-request tests verify actual token accounting, cached-input discounts, per-video/day totals, default/zero/tiny budgets, unknown pricing and explicit overrides.
- Real SQLite concurrency tests verify budget reservation isolation and duplicate in-flight request prevention.
- Timeout, transient rate-limit, permanent auth failure and quota exhaustion tests verify retry behavior, conservative unknown costs, per-run caps and persistent identical-request caps.
- Tests cover midnight rollover, pending reservations after restart, invalid/refused responses, missing usage, recovery after a JSON cache-write failure, and cached analysis with no budget/authorization.
- Streamlit tests cover spending metrics/breakdowns and disabling paid generation when the budget is exhausted while keeping cache-only processing available.
- Configuration serialization, ledger contents and captured logs are checked for test-secret leakage. OpenAI requests remain mocked; no API credits were spent implementing safeguards.
- A real SDK client with a local mock HTTP transport verifies hidden SDK retries stay disabled and a provider error echoing the test API key is not exposed or logged, even with debug logging configured.

## Interactive crop boxes

- Full suite with the opt-in real-browser test enabled: **73 tests passed**. Dependency, compilation and whitespace checks passed.
- Added a local Streamlit v2 component using pointer events, corner handles, aspect-locked resizing, source-edge clamping and region selection for overlapping boxes.
- Unit tests cover source-coordinate mapping, independent region updates, retaining zoom and size during repeated moves, stale event rejection and invalid input.
- Real headless Chrome tests exercise mouse dragging, corner resizing, saved coordinates after reload, active gameplay selection and facecam independence.
- A crop saved through actual browser interaction is rendered with FFmpeg and compared to the preview. Mean absolute channel error stays below 2/255.
- Manual and Facecam + Gameplay modes use interactive boxes; center crop and the existing sliders remain available. Crop changes use the existing per-clip/preset settings and render invalidation workflow.
- No API requests, paid usage or video downloads are involved in crop interaction or its tests.
- Source extraction is mocked in automated tests; tests do not download real YouTube media.
- An integration test uses the real installed yt-dlp library and real FFmpeg against local separate video/audio fixtures, verifying format selection, stream downloading, MP4 merging, AAC finalization, FFprobe validation, and library registration without network access.
- Other tests cover permission checks, URL validation, progress reporting, completed-download reuse, size limits, failed-download cleanup, duplicate job locks and safe errors.
- Streamlit AppTest covers pasting a URL, mandatory permission confirmation, completed-job handling, source selection, local-folder import, and creating an editable clip.
- Node 24.19.0 is available; the downloader enables installed Node/Deno runtimes. The project's FFmpeg path is passed directly to yt-dlp.
- Environment configuration was corrected so the example's bare `FFMPEG_PATH=ffmpeg` and `FFPROBE_PATH=ffprobe` still discover portable workspace tools. Explicit custom executable paths retain precedence.
- Live YouTube availability depends on the video, network and current extractor support; a full network download was not repeated during this extension.

## Entertainment selection diagnosis and improvement

- Final full suite, including real-browser crop tests: **105 tests passed**. Dependency, compilation and whitespace checks passed. Legacy database upgrade preserves existing short clips, decisions, crop settings and rendered-file references.
- Read-only inspection found seven saved AI-style intervals of 5.94, 6.02, 6.26, 6.42, 7.64, 10.4 and 14.2 seconds. Those cannot pass the old validator with the default 20-second minimum. The old UI/schema permitted sub-20 minimum settings without a separate opt-in, and the original settings were not persisted, so the exact historical range cannot be established. A limited attempt to match common settings to the old file-cache keys found no match; no stronger causal claim is made.
- Added explicit short-clip opt-in and checks at raw proposal, sentence-boundary refinement, cache, database insertion, returned persisted result and AI-render stages. Historical clips/files are retained as legacy records instead of being modified or deleted.
- Default selection now targets funny streamer moments and reactions, requires a specific central moment plus full context/payoff evidence, records attribution uncertainty and computes mode-weighted scores locally. Empty selection is successful and cached, and rejection reasons remain available on cached runs.
- Regression tests cover the exact short-duration cases, near-boundary duration violations, weak scores, missing setup/payoffs, game/cutscene-only candidates, uncertain attribution, silence padding, sentence expansion, small-chunk progress and persisted render-policy corruption.
- UI tests exercise explicit short opt-in, custom instructions, local audio cues, controlled feedback, run reporting, and cache-only behavior after feedback changes, while preserving paid-call and batch confirmation gates.
- A real local WAV/FFmpeg test verifies quiet/volume/change cues and cache reuse. Laughter, shouting and emotion remain unknown; no classifier or paid vision model was added.
- Run/model comparisons retain the shared daily ledger and reject unknown prices. Tests verify that custom rates cannot silently transfer to a different model.
- Semantic entertainment quality and real streamer/NPC attribution remain unverified until the user reviews explicitly authorized real API results. No paid request was made for this change. Optional visual analysis is investigated/documented and deferred pending that evaluation.

## Two-step clip creation and review — November 26, 2026

- Full suite with real-browser tests enabled: **109 tests passed**.
- Creation and review are separate stages. Only the chosen AI/manual setup controls appear in creation; review scopes its clip list and Previous/Next actions to one source video.
- Streamlit tests verify crop retention during navigation without auto-keeping clips, Keep & next, kept/Trash filtering, deletion/restoration, source isolation, manual creation handoff and retained setup preferences.
- Database tests verify recoverable deletion persists across restart, retains the original approval/crop/output references and media file, and blocks keeping/rendering a deleted clip until restoration.
- Native Chrome tests exercise stage switching, Keep & next, Delete/Restore, draggable/resizable crops, saved settings after reload and preview/render agreement. UI interaction waits for completed Streamlit runs to avoid racing an in-progress rerender.
- Paid/batch authorization is not retained when those controls are hidden by the review stage. Existing budget/retry/caching tests remain passing. No paid API calls were made.
- Source playback bounds round outward to whole seconds for Streamlit's native player; rendering continues to use exact timestamps. Rendered MP4 files have a browser download action.
- Deletion is a recoverable Trash operation rather than permanent media removal; source files, feedback and rendered files are preserved. No permanent disk-cleanup feature is claimed.

## Manual editing, audio and preset reliability — November 26, 2026

- Full suite with real-browser tests enabled: **111 tests passed**. No paid API requests were made.
- Manual clipping is the default for new sessions. The editor has one preview area switching between crop boxes, a composition still and the rendered MP4. Still frames are labeled as having no audio. The duplicate source/video/composition players were removed from review.
- Crop and overlay edits persist immediately, including after browser reload, and invalidate/hide an older render. Completing a render switches the same area to the new file. NVENC and CPU fallback remain supported.
- Output audio is explicitly AAC-LC stereo, 48 kHz; the native player is unmuted. Chrome tests play the exact served MP4 and verify decoded audio bytes. FFmpeg tests also verify real non-silent decoded samples and compare the rendered image with the expected split-screen composition.
- Preset saving retains the source creator and immediately selects the saved preset. Saved creators can be browsed across sources; applying a preset persists the framing immediately. Reload tests verify creator and preset discovery.
- A local 1.5-second check using existing source footage and saved 46/54 split settings produced audible audio (decoded RMS 0.2379) and mean preview/render pixel error 0.992/255. Artifacts are in ignored `data/previews/manual-flow-check/`; existing clip decisions and original media were untouched.
- Existing rendered files inspected during diagnosis already contained AAC audio and non-silent samples. Actual speaker output and OS/browser volume settings cannot be verified from the automated checks.

### Follow-up: audible playback controls

- The current 6–25 second manual render has two non-silent AAC channels (mean volume -22.7 dB). Playing that exact served MP4 through the running app in Chrome produced a non-zero Web Audio signal (RMS 0.0532), with player mute off and volume 100%. This does not reproduce or resolve every cause of silent playback on the user's browser/output device.
- Source and rendered playback now include **Play with sound**, a local browser control that resets mute/volume and calls `play()` directly from a user click without a Python rerun. Status follows native volume/play/pause/error events. Each player is scoped by container; there is still one rendered preview.
- The browser regression deliberately mutes the native player and sets volume to zero, clicks the actual sound control, and verifies volume 100%, unmuted playback and a non-silent Web Audio waveform. This strengthens the earlier decoded-byte test, which could pass even for silent samples.

## Production workspace redesign — November 26, 2026

- Full suite with native Chrome tests: **115 passed**. No OpenAI credits or YouTube uploads were used.
- Audited the previous stacked editor and separated it into Projects, Import, Discover, Editor, Review, Publish and Settings. Each imported source is a project; sidebar navigation preserves source context.
- Dark charcoal shell with blue/purple accents, compact navigation, project progress cards and paginated candidate cards. Discovery uses cached 480-pixel thumbnails and on-demand source playback instead of prerendering every candidate.
- Editor has a footage-scoped clip library, source crop canvas and exact vertical composition, one contextual inspector, a visual two-handle trim range with numeric fallback, source playback and sticky Save Changes / Render Preview / Approve Clip actions. Only the active inspector's controls are rendered.
- Session drafts survive inspector switching. Save / Discard / Stay guards protect navigation away from unsaved work. This replaces the earlier autosave behavior; explicit Save Changes persists edits across browser restart. Old renders are hidden while the draft differs from the saved media settings.
- Atomic saves preserve unrelated settings, reject duplicate/out-of-range trims, and retain saved AI duration policies. Metadata edits retain encoded media but clear publishing approval. Media/trim edits invalidate the render and approval while preserving the original files.
- Review separates selected, rendered and publishing-approved states, supports metadata edits and local batch renders, and retains partial batch results on failures. Publish exposes approved clips and disabled future-integration fields, with no fake upload/authentication actions.
- Prime Clips is a generated local watermark preset. It can be automatically applied to new clips or disabled in Branding settings; existing clips retain their settings. Creator crop presets and basic caption size/placement presets are available contextually.
- Technical preferences are stored separately in SQLite without credentials. UI and CLI pipelines share persisted limits; lowering spending/retry limits is enforced transactionally for already running ledger instances. Switching models clears custom pricing tied to another model. Existing reservation, retry, caching and secret-handling tests remain passing.
- Browser tests cover dragging/resizing, split independence, preset save/reload, draft navigation guards, recoverable deletion, served MP4 playback and the actual Web Audio waveform. Streamlit tests cover inspector isolation, trim synchronization, metadata, review/approval, branding defaults and setting persistence.
- Timeline uses Streamlit range handles and native playback, rather than a frame-accurate NLE timeline. Transcript text correction, extra caption font/color editing and YouTube authentication/upload/scheduling remain unimplemented and are labeled accordingly.
- Restarted the local app and checked the saved source project in Chrome: two split-screen crop regions, only the Framing inspector visible, no spending controls in the Editor, zero browser/application errors and no upload button in Publish. Local screenshots are in ignored `data/previews/ui-redesign/`.

## Ordered combined MP4 downloads

- Full suite with real-browser tests enabled: **119 passed**.
- Publish now has a project-scoped assembly panel for kept clips with a current rendered file. Include/exclude controls, up/down movement, Random order and Reset to source order persist in SQLite. Random order runs once per click and shuffles the included sequence; reruns do not reshuffle it.
- Build combined MP4 concatenates the displayed sequence back to back, retaining the finished framing/captions/watermarks and normalizing H.264/AAC stereo output. Silent inputs get matching silence to retain subsequent audio timing. NVENC falls back to CPU. Writes are atomic and individual clips/approval states are untouched.
- Ordered clip IDs, render identities and file versions determine the combined-file cache under ignored `data/compilations/`. A changed order, selection or source render cannot expose an older compilation as the matching download.
- Real FFmpeg tests verify blue/silent then red/tone order by decoded pixels, duration, audio RMS/frequency, 1080 × 1920 H.264 output, and forced NVENC failure with CPU fallback. AppTest verifies ordering, shuffle, exclusions, cache reuse, restart persistence and invalid/trash/cross-project rejection.
- A real Chrome test moves clips, shuffles, builds the video and downloads the exact MP4 through the browser; FFprobe verifies dimensions, total duration and audio. No API credits or uploads are used.

## Windows launcher shutdown

- Full regression suite including real browser and isolated Windows console tests: **123 passed**. A docstring escape warning observed during that run was corrected and checked with warnings treated as errors.
- Diagnosed the reported Ctrl+C failure: the HTTP server was no longer listening, but its virtualenv Python launcher and Streamlit interpreter were still running. Confirmed their command identity and parent/child relationship before stopping only that process tree.
- `start.ps1 editor` now runs a foreground supervisor. It handles console interrupts, requests graceful Streamlit shutdown and terminates its own process tree after a short grace period if cleanup hangs. PowerShell's finally block invokes an ownership-checked hidden cleanup helper as an additional fallback.
- `start.ps1 stop` requests shutdown from a separate terminal. Ignored `.runtime/` records process IDs, creation times and a random ownership token. Creation-time checks prevent stale/reused PIDs from targeting another process; another launcher's cleanup cannot stop the current owner.
- Isolated real PowerShell console tests send an actual Ctrl+C console event, verify exit and a closed port, exercise the separate stop command, and ensure a rejected duplicate start does not stop the existing test server. A separate test forces cleanup of an interpreter that ignores interrupts, including the virtualenv redirector's child.
- Windows console/process-tree tests require execution outside the restricted sandbox because Windows denied process-tree termination inside it. They use temporary runtime state and dynamically allocated ports, with no interaction with the user's app, no API calls and no uploads. The user's app is left stopped.

## Homepage project management

- Full regression suite with browser and Windows launcher tests enabled: **129 passed**.
- New project opens an inline homepage import form with an optional project name and the existing YouTube/local-file authorization controls. Completed imports return to the homepage and select the project. Names are stored separately from source titles.
- Project cards support Delete project, explicit confirmation/cancellation, Project Trash and Restore project. Soft deletion hides projects and their clips from active production views, clears publishing approval, and retains footage, per-clip settings, transcripts, feedback, analysis reports, compilation order/exports and API spending history. Reimporting the same footage restores its existing project.
- Compatible SQLite source-column migrations preserve existing projects. Processing/editing of a trashed project is rejected, deletion is blocked during processing, and a browser with stale editor context recovers when another session deletes its project. API history still resolves names for trashed projects.
- The browser regression found that Streamlit's transparent toolbar intercepted homepage New project clicks. Pointer interception was corrected, and a real Chrome test now creates a named project from local media, confirms deletion, switches to Project Trash and restores it.
- Additional tests cover cancellation, deleting the last active project, mocked YouTube creation, preservation of files/settings/reports, retained daily API spending, automatic restoration on reimport and stale-context recovery. No real API requests, downloads, uploads or user-project deletions were used in testing.
