# Auto_Clip

Local tooling to turn authorized footage into vertical clips. The core pipeline is available through the CLI, with a Streamlit clip editor for center cropping, manual cropping, and **Facecam + Gameplay** split-screen layouts. YouTube publishing remains planned. See [CHECKLIST.md](CHECKLIST.md).

Import footage → transcribe locally → propose highlights from transcript text → select clips → render. Original footage stays unchanged. The app supports authorized YouTube URL downloads and local files. Paid AI calls require `--allow-api`. There is no upload functionality yet.

## Windows PowerShell setup

Python 3.11 is the target; 3.12 is also supported. Install FFmpeg with both `ffmpeg.exe` and `ffprobe.exe` on PATH, or set absolute paths in `.env`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

For an existing Python 3.12 installation outside PATH:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m venv .venv
```

Add your OpenAI API key to `.env` locally. Git ignores `.env`, default credential filenames, `.venv`, `.tools`, footage, transcripts, and databases. Keep credentials out of the repository under any other filenames too.

```powershell
# Simple startup command; prints dependency diagnostics.
powershell -ExecutionPolicy Bypass -File .\start.ps1
# Equivalent without a script:
.\.venv\Scripts\python.exe -m auto_clip doctor
```

`doctor` exits nonzero for missing core dependencies. A missing API key is reported but does not block import/render. Portable FFmpeg builds under `.tools/<build>/bin` are discovered automatically. Explicit `.env` paths take precedence.

## Clip editor and split-screen framing

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 editor
# Or:
.\.venv\Scripts\python.exe -m auto_clip.launcher start
```

Open `http://127.0.0.1:8501`. Auto_Clip uses a dark production workspace with persistent navigation. Each imported source video is a project; choose the **Current project** in the sidebar. Moving between workspaces retains that project.

Keep the launching terminal open. **Ctrl+C** requests shutdown; if Streamlit hangs during cleanup, the launcher terminates its own server process tree after a short grace period. PowerShell also runs an ownership-checked cleanup helper when its native invocation is interrupted. For an explicit stop from another terminal in the project, use:

```powershell
.\start.ps1 stop
```

The launcher records only process IDs, creation times and a random ownership token in ignored `.runtime/`. The stop command verifies process creation times before terminating a server; stale records cannot target a reused PID. A second managed launch refuses to start instead of silently creating another server. To use another port, run `.\start.ps1 editor --port 8502`. Direct `python -m streamlit run` bypasses this shutdown protection.

### Production workspaces

| Workspace | Purpose |
| --- | --- |
| **Projects** | Create named projects directly on the homepage, resume/open exports, confirm deletion and restore from Project Trash. |
| **Import** | YouTube/local ingestion, source information, Manual or AI setup and authorized highlight generation. |
| **Discover** | Lightweight candidate cards with title, duration, timestamp, ranking, explanation, preview, Keep/Reject and multiple selection. |
| **Editor** | Clip library, source crop canvas and vertical composition, contextual inspector, trim timeline and sticky actions. |
| **Review** | Selected/rendered/approved queue, final playback, metadata editing, batch rendering and final publishing approval. |
| **Publish** | Arrange rendered clips and download one combined MP4. Approved queue and disabled future YouTube channel/privacy/schedule fields. |
| **Settings** | General paths, AI/transcription defaults, API spending/limits, rendering, branding and creator presets. |

On the **Projects** homepage, click **New project**, optionally enter a project name, then import a YouTube URL or a local video in the inline form. The new project appears on the homepage and is selected in the sidebar. Project names are separate from the source video's original title. Importing the same footage again opens its existing project and restores it if it was in Trash, preserving its clips and cached work.

Each active project card has **Delete project**. Review the confirmation, then click **Move project to Trash** or **Cancel deletion**. Deleted projects disappear from the active homepage, sidebar and production workspaces. Choose **Project Trash** on the homepage and click **Restore project** to recover the project with its clips, crop settings, metadata, feedback and exports. Original footage, transcripts, cached analysis, combined exports and API spending records are retained; this does not permanently delete media or free disk space. Final publishing approval is cleared and must be renewed after restoration. Deletion is blocked while that project is processing.

**Manual flow:** Import footage, choose **Manual clipping**, enter the initial range and click **Create clip**. The clip opens in Editor. Choose framing and drag/resize the source boxes. Use the timeline's two handles or **Precise trim points** to change the interval. **Preview position** chooses the representative source frame; **Play selected range** opens source playback with native play/pause/scrubbing. Native source playback rounds bounds outward to whole seconds, while rendering uses exact trim points.

**AI flow:** In Import, choose **AI clipping**, set the maximum clip count and duration range, modes and custom instructions, then explicitly authorize paid processing and click **Generate Highlights**. Advanced model/quality controls are collapsed. Download, transcription and AI progress share a processing area. Completed suggestions open Discover. Candidate cards use cached 480-pixel source thumbnails and on-demand source playback; they do not prerender every vertical output.

The Editor shows only the selected inspector: **Framing**, **Captions**, **Branding** or **Metadata**. Crop, caption, watermark, metadata and trim changes remain in a session draft while switching tabs. **Save Changes** persists them; leaving a changed clip offers Save and continue, Discard and continue or Stay in editor. Unsaved drafts do not survive closing/reloading the browser session, so save before a restart. Changing a hidden inspector never overwrites another inspector's settings.

**Render Preview** saves the draft, keeps the clip and renders its current settings. The center area switches from crop/composition stills to the finished MP4. Unsaved changes hide an outdated render. **Approve Clip** is available only for a saved, kept, rendered clip and marks it approved for publishing; it does not upload it. Metadata-only edits preserve the encoded video and clear final approval. Trim/crop/caption/branding changes invalidate both the render and final approval. Existing rendered files and original footage are retained on disk.

Use **Play with sound** under a video to reset the player mute/volume and start playback through a direct browser click. The status reports native player mute, volume or errors. Tab/site muting and Windows output routing are separate. **Download MP4** lets you compare the exact file in Windows Media Player. Still-frame previews have no audio.

Editor **Delete clip** uses recoverable Trash. Select **Trash** in its library or Discover to restore a clip; source files, crop settings, feedback and rendered files remain. Discover's **Reject** is a review decision and has its own filter. Neither action permanently frees disk space.

### Download a combined video

In **Publish**, use **Combine clips into one MP4**. All kept clips with a current rendered file from the current project appear in **Final video order**; publishing approval is not required for a local download. Keep/render missing clips in Editor or Review first.

- Check the clips to include. Use the up/down arrows to rearrange the rows.
- **Random order** shuffles the included clips once per click. **Reset to source order** restores chronological order. The displayed sequence and excluded clips are saved per project, including across restarts.
- Click **Build combined MP4**, then **Download combined MP4**. Optionally enable **Preview combined MP4** to play the exact combined file with sound.

Clips play back to back with no transitions. Their rendered crops, captions and branding are retained. FFmpeg normalizes the finished videos to the configured vertical H.264 output and AAC stereo audio, with NVENC acceleration and CPU fallback. A clip without audio gets silence for its duration so subsequent audio remains aligned. Original footage, individual exports and approval states stay unchanged. No AI request or YouTube upload is made.

Combined files are cached under ignored `data/compilations/`. The cache identity includes the exact ordered clip list and current rendered-file versions. Changing the selected clips, order or a clip's saved render requires building the matching combined video before its download appears. Older combined files remain on disk.

### Presets and settings

**Creator crop presets** live in the Framing inspector. Saving remembers the source creator; Browse saved creators exposes presets across projects. Applying a preset changes only the framing draft. Save Changes persists it. Caption presets provide three size/placement styles using the existing white text/outline renderer; transcript text correction and additional font/color editing are not implemented.

The Branding inspector supports local watermark upload/path, independent placement, size/opacity and saved global presets. **Prime Clips** is included and applies automatically to new clips by default. Disable or change this under **Settings / Branding**. Existing clips keep their branding.

Settings saves non-secret preferences in SQLite, including AI/transcription defaults, CPU encoding preference and the daily API limit (default $0.50). Changing the default model clears custom prices tied to the previous model. Paid confirmation, atomic reservations, cache reuse, bounded requests and a maximum of three attempts remain enforced by the existing services. Settings never displays or stores the API key; credentials remain in `.env`. Restart the app after installing dependencies or changing source code: the local server deliberately disables automatic source watching.

### Download from a YouTube URL

1. Under **Import video → YouTube URL**, paste the video URL.
2. Confirm permission to download, edit and redistribute it.
3. Click **Download MP4 and add to library**. Progress updates while the download runs in a local background thread.
4. The app runs yt-dlp's `bv*+ba/b` format selection, uses the project's FFmpeg to merge separate video/audio streams into MP4, and finalizes AAC audio while copying the video stream. FFmpeg does not need to be on your terminal's PATH.
5. The completed file is saved as `input_videos/YouTube-VIDEO_ID.mp4` and registered automatically. The source is selected for you; choose **AI clipping** or **Manual clipping** in Import.

Repeated downloads of the same video reuse the app's completed MP4. Downloads are validated before registration; temporary streams are cleaned up after normal failures. Source size and free-space limits apply. Playlist URLs are reduced to the single video; active/upcoming livestreams are rejected. No browser cookies, login bypass, or DRM circumvention is configured. Errors preserve any completed MP4 so a failed library import can be retried without another download. A process crash can leave a `.lock` file; remove that lock only after confirming no matching download is running.

Under **Input videos folder**, select and preview files, click **Open input videos folder** to open Explorer, or **Add selected file to library** to import an existing video. Files added outside the app appear after **Refresh video list**. The folder is already excluded from Git. `INPUT_VIDEOS_DIR` can change its location; add a corresponding ignore rule if you choose another directory inside the repository.

YouTube extraction uses the installed [yt-dlp library](https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp). Its default dependencies include the EJS component; the app enables an installed Node or Deno runtime. See the upstream [JavaScript runtime setup](https://github.com/yt-dlp/yt-dlp/wiki/EJS) if extraction fails. Update dependencies with `.\.venv\Scripts\python.exe -m pip install -r requirements.txt --upgrade` when a platform change requires a newer yt-dlp. Restart the app after installing dependencies or changing its source files.

### Generate clips with AI

1. Add `OPENAI_API_KEY` and your chosen `OPENAI_MODEL` to `.env`, then restart the app. The key is never displayed. The panel reports configuration presence; this does not verify billing or model access.
2. In **Import**, select the source in the sidebar and choose **AI clipping**.
3. Choose the clipping modes (default **Funny moments + Streamer reactions**), optional custom instructions, and a maximum of 1–15 clips (default 8). Full clips default to 20–60 seconds; lowering the minimum below 20 requires **Allow shorter clips (under 20 seconds)**. Returning fewer clips or zero is valid.
4. Confirm **I authorize paid OpenAI API requests for this analysis** and click **Generate AI clips**. The app transcribes locally if necessary, reuses transcript/analysis caches, and sends only transcript text to OpenAI. Processing runs in a local background thread with progress.
5. Optionally check **Also render suggested clips automatically** before generating. This selects and renders only the suggestions returned by this analysis. New clips use center crop; existing edits are retained and rejected clips are skipped. Individual render failures do not discard the other results. Uploads never happen automatically.
6. The top result opens in **Discover**. Browse that source's clips, inspect selection details, keep/delete choices and adjust framing/captions. Completed MP4s are under `data/rendered` and appear in the editor's **Rendered clip** player.

**Use cached AI analysis only** performs no OpenAI calls and works without a key or paid authorization when a matching completed analysis cache exists. If it does not, the app stops before the API request. Re-analysis preserves existing review decisions and settings; it does not automatically render unrelated saved/manual clips. Fewer than the requested count can be returned when unsuitable or overlapping candidates are filtered out.

### Entertainment-focused selection

The `auto-clip-entertainment-v2` prompt replaces the generic excitement/engagement prompt. Supported modes are **Funny moments**, **Streamer reactions**, **Gaming highlights**, **Storytelling**, **Controversial opinions**, **Educational content**, **General highlights**, and **Custom instructions**. Combine modes to average their score weights, or deselect the defaults to switch categories. Custom instructions can refine any mode; choosing Custom instructions itself requires some text.

In streamer/gaming modes the model must identify a specific entertaining moment, then choose a full clip containing the relevant setup, build-up, payoff and reaction. Ordinary gameplay, NPC dialogue, cutscene-only spectacle, generic narration and incomplete jokes are discouraged. Proposals include a central moment, setup/payoff evidence, dialogue-source attribution and uncertainty. Transcript text cannot reliably distinguish the streamer from the game, so uncertain attribution remains visible instead of being presented as fact.

Local scoring uses **humour, entertainment, streamer reaction, opening hook, standalone context, payoff, pacing, and confidence**, with mode-specific weights. Silence, weak context/payoff, uncertain attribution and suspected cutscene dialogue reduce rankings. Incomplete context/payoffs, excessive silence, strongly suspected game-only dialogue in gaming modes, unsupported moments and below-threshold proposals are rejected. These are subjective editorial rankings, not predictions of actual performance.

Duration checks apply to raw proposals, sentence-boundary refinements, cached results, database insertion, persisted results returned by the pipeline, and AI rendering. Raw sub-minimum proposals are rejected rather than padded with silence. Valid proposals may expand to natural word/sentence boundaries within the context allowance; they are rejected if that expansion violates the configured range. Chunk overlap includes the maximum clip length plus setup/reaction context, subject to a bounded character budget so small chunks cannot produce near-identical request loops. When context is missing at an edge, abstention is preferred.

**Diagnosis of the earlier seven-second outputs:** the inspected database contained seven AI-style clips ranging from 5.94 to 14.2 seconds. The old validator would reject those at a 20-second minimum, but the UI/schema allowed a minimum as low as one second without an explicit opt-in; selection options were not recorded on clips, and database/render boundaries did not enforce an AI duration policy. The original run's settings cannot be proven from those records. The old prompt also gave cinematic excitement equal prominence with humour. New AI records retain their policy and prompt version. Existing clips, files, crops and caches are preserved; old records are marked **legacy**, and analysis reports retain the selection range. A zero-result run does not relabel an older sidebar clip as a new suggestion.

The new prompt/schema/options use new cache identities; old analysis is kept but not silently reused as a v2 result. Existing transcripts and media/render caches remain. Re-analysis requires the normal explicit API authorization and budget checks. No live entertainment-quality improvement has been measured automatically; review new results on your footage using the feedback workflow below.

### Optional local audio cues

Enable **Selection quality and context → Use local audio cues (experimental)**, or pass `--audio-cues` to CLI analysis. A streaming FFmpeg/NumPy pass decodes local mono audio into one-second RMS/peak/change windows and caches them per source under `data/audio_analysis`. A bounded summary of at most 32 salient windows is combined with transcript word activity and speech-gap information in the same protected text request. Raw audio is not uploaded, and the local pass itself makes no API calls.

These cues cover relative volume peaks, abrupt level changes, rapid word activity, quiet audio and transcript-supported speech gaps. They are not classifiers for humour, speaker identity, laughter, shouting or emotions: those labels remain **unknown**. Explosions, music and cutscenes can produce identical acoustic cues. Source audio and transcript timestamps are combined as uncertain context, never automatic proof that a clip is entertaining.

Libraries investigated: [Librosa's RMS implementation](https://github.com/librosa/librosa/blob/main/librosa/feature/spectral.py) provides comparable energy features; the current lightweight path uses NumPy already required by Faster-Whisper. [Silero VAD](https://github.com/snakers4/silero-vad) is already used through Faster-Whisper's VAD-filtered transcription; this feature does not add a separate speaker detector. [PANNs audio-event models](https://github.com/qiuqiangkong/audioset_tagging_cnn) are a possible later experiment but require additional model/runtime validation before labeling laughter or shouting reliably. No additional model download is introduced here.

### Feedback and evaluation

Open **Selection details and clip feedback** for a clip. Inspect the specific moment, attribution, eight individual scores and warnings. Save **Good clip**, **Bad clip**, **Not funny**, **Missing context**, **Cutscene or gameplay only**, **Bad timestamps**, **Too short**, or **Too long**, with an optional local note.

SQLite stores the feedback. Future prompts receive bounded counts from the same modes and creator, using the most recent label per clip. Free-text notes stay local rather than becoming model instructions. For a legacy clip with no saved modes, feedback uses the modes currently selected in the AI panel. This is prompt refinement, not model training. Because feedback changes analysis context, it can create a new cache identity; cache-only processing stops instead of silently charging for the changed prompt.

Under **Compare analysis runs / evaluation**, compare saved runs on the same source. Change modes, custom instructions, or **AI model for this run**, explicitly authorize one run at a time, and then rate the resulting clips. Reports include accepted intervals and score snapshots, rejection reasons, duration compliance, processing time, newly incurred estimated API cost, cache status, and current user ratings. You can download the selected JSON report. Request prices must be known; switching models never reuses a custom rate from a different model and never changes the shared daily budget. To use an unlisted model, configure it and its prices in `.env` as described under cost protection.

Optional visual analysis remains a later experiment after review of these transcript/audio results. [MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker) can provide landmarks, blendshapes and transformation matrices; these would be reaction proxies, not certain emotional labels. A future implementation should reuse the saved creator facecam crop, sample locally at a bounded interval and shortlist moments. Any selective paid vision step needs separate explicit authorization, supported-model image pricing/reservations and new budget tests. The current text-token guard must not be reused to guess image costs, and this version sends no video frames to OpenAI.

### Adjust framing

1. Choose **Facecam + Gameplay**. The default layout uses 30% facecam above 70% gameplay.
2. Adjust **Facecam height (%)** between 10% and 90%. Both panel heights are rounded to even output pixels for H.264.
3. In the Editor source crop canvas, select **Facecam** or **Gameplay** above the source frame. Drag inside the active box to move it, or drag any corner handle to resize it. **Manual crop** supports the same interaction with one box. Resizing keeps the panel's aspect ratio, and boxes stay inside the source. Crop changes update the session draft on release; the adjacent vertical composition updates through the same FFmpeg graph.
4. Use **Fine-tune crop with sliders** for independent position, crop width/height, or zoom adjustments. Dragging keeps the current size/zoom; resizing sets the selected region's zoom to 1 and stores the new bounds. The final crop snaps to even source pixels for H.264, so very small release-time adjustments are expected. The vertical composition uses the same FFmpeg crop, scale, vstack, and overlay graph as rendering. Scrub **Preview position** to edit a different representative frame.
5. Under **Captions and watermark**, click **Transcribe video** to generate and save word timestamps locally, then enable **Automatic captions**. This transcribes the whole source once and reuses the result across its clips, with no OpenAI API call. The first run may download model weights; CPU fallback on long videos can take several minutes. You can also enter a local watermark image path. Placement controls refer to the final output, independently of panel boundaries. Captions use clip-relative timing; watermark positions are relative to available space after accounting for image size.
6. Click **Save Changes**, then **Render Preview** when you want the finished MP4. Changes invalidate the previous render and final upload approval. CLI `render` uses these saved settings too.

**Center crop** remains the default for existing clips. **Manual crop** provides one adjustable crop using the same geometry. Switching modes retains each region's controls. **Reset crop** restores crop defaults without resetting captions or the watermark.

Dragging updates the session draft; click **Save Changes** to persist the clip or **Save current crop as preset** to reuse its framing. Captions and watermark placement are unaffected by dragging. The interactive control uses locally served Streamlit component code with no external JavaScript libraries or additional API calls. Streamlit 1.67 or newer is required; update `requirements.txt` dependencies if needed.

Under **Creator crop presets**, enter a creator and preset name, then save or apply the crop. Presets contain framing settings only, use normalized coordinates across resolutions, and do not overwrite a clip's caption or watermark placement. Saving a preset retains the creator on the source footage and selects the saved preset immediately. **Browse saved creators** also exposes presets from other creators. Applying a preset updates the current clip draft; Save Changes persists it. SQLite stores settings separately for every clip. Schema additions are compatible with existing databases and preserve unrelated settings.

Automatic captions and watermark composition were added with this editor because this checkout had neither previously. It also had no YouTube uploader to integrate or remove; that remains a separate planned feature. Advanced caption editing and automatic facecam detection are not implemented.

## Workflow

Place your source MP4, MOV, MKV, or WebM files in `input_videos/` at the project root. Its contents are ignored by Git, except the empty folder placeholder. Loose video files elsewhere in the project are also ignored. Imported copies and rendered outputs remain in the already ignored `data/` directory.

Adding a file to the folder outside the app does not register it automatically. Use **Input videos folder → Add selected file to library**, or register it with:

```powershell
.\.venv\Scripts\python.exe -m auto_clip import --file '.\input_videos\your-video.mp4' --authorized
```

Use footage you have permission to edit and redistribute. Optional YouTube oEmbed metadata identifies the source; duration comes from imported footage. Replace `VIDEO_ID` with a real 11-character ID.

```powershell
.\.venv\Scripts\python.exe -m auto_clip source-info 'https://www.youtube.com/watch?v=VIDEO_ID'
.\.venv\Scripts\python.exe -m auto_clip import --file 'C:\Videos\authorized.mp4' --youtube-url 'https://www.youtube.com/watch?v=VIDEO_ID' --authorized

# Or use a creator-provided final HTTPS media URL:
.\.venv\Scripts\python.exe -m auto_clip import --media-url 'https://creator.example/authorized.mp4' --authorized
.\.venv\Scripts\python.exe -m auto_clip sources

# SOURCE_ID is the full hash returned by import. --allow-api authorizes paid calls.
.\.venv\Scripts\python.exe -m auto_clip analyze SOURCE_ID --count 8 --min-duration 20 --max-duration 60 --allow-api
.\.venv\Scripts\python.exe -m auto_clip clips --source-id SOURCE_ID
.\.venv\Scripts\python.exe -m auto_clip decide CLIP_ID selected
.\.venv\Scripts\python.exe -m auto_clip render CLIP_ID

# Reject or restore a candidate:
.\.venv\Scripts\python.exe -m auto_clip decide CLIP_ID rejected
.\.venv\Scripts\python.exe -m auto_clip decide CLIP_ID generated
```

All commands also work through `start.ps1`, for example `powershell -ExecutionPolicy Bypass -File .\start.ps1 sources`. Selection authorizes local rendering only; publishing will require its own final approval.

Analysis transcribes locally first, even without `--allow-api`, and stops before uncached API requests if authorization is absent. The first Whisper run downloads model weights and needs network access. Transcription initially supports English. AI scores are subjective rankings, not predictions of views. Fewer clips may be returned when insufficient distinct, valid highlights exist.

For captions alone, the editor's **Transcribe video** button or CLI `python -m auto_clip transcribe SOURCE_ID` runs only local transcription. It persists the transcript independently of highlight detection and does not need an OpenAI key. While captions are enabled without a transcript, the editor shows a framing preview and disables rendering until transcription succeeds.

## Configuration, caches and recovery

See [.env.example](.env.example). `OPENAI_MODEL` defaults to `gpt-4o-mini`; choose an accessible model supporting Responses Structured Outputs. `MAX_API_REQUESTS`, `MAX_TRANSCRIPT_CHARS`, and `MAX_OUTPUT_TOKENS` bound analysis per invocation. A persistent daily spending guard is described below. SDK retries are disabled; the app performs at most three total attempts per identical request, including the initial attempt. Retries also count against the per-run request cap and daily budget.

### API cost protection

```env
DAILY_API_LIMIT_USD=0.50
EXPENSIVE_BATCH_USD=0.10
API_RETRY_ATTEMPTS=3
API_BUDGET_TIMEZONE=America/Toronto
```

Defaults apply even if your existing `.env` does not contain these new settings. Restart after configuration changes. A limit of zero disables new paid requests. `API_RETRY_ATTEMPTS` accepts 1–3 and means total attempts, not three additional retries.

The dashboard's **API spending** section shows today's estimated USD cost, pending reservations, daily limit and available balance. **API usage details** breaks down requests, input tokens, cached input tokens, output tokens and costs by video/day/request. CLI users can run `python -m auto_clip api-usage`.

Before each submission the app reserves a conservative maximum covering the UTF-8 byte lengths of the instructions, transcript JSON and output schema, an overhead allowance, and the full output-token cap. It uses the more expensive of cached/uncached input pricing for reservations and standard service-tier pricing. An atomic SQLite transaction checks all spending and pending reservations before allowing the request. Concurrent sessions using the same `DATA_DIR` share this protection. The run preflight stops before any paid requests if the initial uncached pass cannot fit the available budget. Retries are checked individually too.

Returned usage replaces the reservation with a token-based estimate, including discounted cached input. Timeouts, server failures, missing usage and other uncertain outcomes retain the full reserved estimate. In-flight reservations survive restarts and count against the available budget across midnight; they do not expire automatically. If a process crashes during a request, identical analysis stays blocked until the interrupted entry is investigated against provider usage. This intentionally favors avoiding duplicate charges. Usage is attributed to the submission date in `API_BUDGET_TIMEZONE`; settled earlier days remain in history.

Network/timeouts, transient rate limits, conflicts and server failures get bounded backoff retries. Authentication, invalid requests and exhausted provider quota are not automatically retried. Every identical request fingerprint has a persistent three-attempt cap (or your lower configured cap), including user-invoked repeats. Unusable/refused results record their usage and block identical paid repeats; adjust the analysis settings before trying another paid request. The SDK cannot add hidden retries. No automatic request loop runs after a job stops.

Multi-request analyses and runs whose conservative retry-inclusive estimate meets `EXPENSIVE_BATCH_USD` require a second explicit batch confirmation, in addition to paid-call authorization. The UI shows a conservative configured maximum before transcription and an exact request plan when the transcript exists. Both are estimates. CLI users must pass `--allow-api --confirm-expensive-batch` for these jobs. Neither confirmation bypasses the daily spending guard.

Successful chunk results are committed to SQLite together with their usage before the JSON file cache is written, preventing another charge if a cache-file write fails. Complete analysis and transcript caches remain supported. Cache-only analysis does not require a key, a remaining budget, or paid/batch approval. An identical in-flight request is blocked rather than submitted concurrently.

Built-in standard text rates cover `gpt-4o-mini`, `gpt-4.1-mini` and their listed snapshots. Rates were checked on November 24, 2026 against the official [GPT-4o mini pricing](https://openai.com/index/api-prompt-caching/) and [GPT-4.1 mini pricing](https://developers.openai.com/api/docs/models/gpt-4.1-mini). For another model, set both `API_INPUT_USD_PER_MILLION` and `API_OUTPUT_USD_PER_MILLION` using its current rates. Optionally set `API_CACHED_INPUT_USD_PER_MILLION`; otherwise the input rate is used conservatively. Unknown/unpriced models fail closed. Explicit pricing overrides are also available for built-in models.

This is an application-level estimate, not an OpenAI billing hard cap or invoice. It depends on accurate configured pricing and does not include other applications, API activity before tracking was installed, taxes, or provider-specific charges. Missing token usage is shown as unknown and costs remain conservative. Token fields follow the official [Responses usage format](https://developers.openai.com/api/reference/resources/responses/methods/create). The app never stores the API key in the ledger, request fingerprints, serialized settings or public SDK error messages.

Sources use SHA-256 filenames under `data/sources/`. Transcripts, analysis chunks and renders have separate caches. `data/auto_clip.sqlite3` persists sources, candidates, decisions and render paths. Re-importing identical footage returns its existing record and original attribution. Re-analysis adds new timestamp ranges without overwriting decisions. Successful chunks survive later failures; rerun the same command to reuse them. Terminal output shows pipeline progress; SQLite stores the current processing stage. Downloads use a local background thread with UI progress. Other pipeline steps remain synchronous; avoid running multiple processing commands at once. The download and managed source copy each occupy disk space.

Direct imports support final HTTPS URLs with `.mp4`, `.mov`, `.mkv`, or `.webm` paths, including signed query parameters. Redirects and YouTube playback URLs are rejected. Downloads are streamed with file-size and free-space checks. Local sources are probed before copying. Subprocesses use argument arrays, never shell-built commands.

Renders use H.264/AAC MP4, yuv420p, 30 FPS, 1080 × 1920, with the selected framing mode. Silent sources remain silent. NVENC is attempted first, then libx264 on failure; use `render CLIP_ID --cpu` to force software encoding. Caption and watermark assets are applied after the regions are stacked. Render cache keys include framing, overlay settings, and transcript/watermark contents.

## GPU troubleshooting

The RTX 4060 driver alone does not supply all transcription runtime libraries. Follow the [Faster-Whisper GPU requirements](https://github.com/SYSTRAN/faster-whisper#gpu) for compatible CUDA cuBLAS and cuDNN. Missing GPU libraries trigger an int8 CPU retry, including errors during lazy segment iteration. `DEVICE=cpu` avoids the GPU attempt. `DEVICE=cuda` prefers CUDA while retaining CPU fallback. Model-download failures or damaged footage still require attention.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

Optional mouse-interaction tests require `requirements-dev.txt` and installed Chrome:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:AUTO_CLIP_BROWSER_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest tests\test_crop_browser.py -q
```

The browser test uses an isolated local database and synthetic footage with API access disabled. It exercises real dragging/resizing, independent split-screen regions, saved settings after reload, and preview/render agreement. Regular tests also cover coordinate conversion, stale-event rejection and movement without cumulative crop shrinkage.

Tests mock paid API calls and speech inference. Real-media integration tests create synthetic audiovisual footage with FFmpeg, import it, render and probe a vertical MP4, and exercise the pipeline with mocked speech/AI. They skip if FFmpeg/FFprobe are unavailable. Synthetic tones do not test speech accuracy. Tests never upload to YouTube.

For an additional real speech check, provide an authorized local audio fixture:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_local 'C:\Audio\authorized-speech.wav' --model tiny
```

This downloads free model weights into `data/models` when needed and creates a test video and transcript under `data`. It never calls OpenAI. PyAV is constrained below version 17 because the initial installed version 19 removed an argument used by Faster-Whisper 1.2. See [VERIFICATION.md](VERIFICATION.md) for results from this workspace.

API references: official [Responses Structured Outputs example](https://github.com/openai/openai-python/blob/main/examples/responses/structured_outputs.py), [Faster-Whisper word timestamps](https://github.com/SYSTRAN/faster-whisper#word-level-timestamps), and [FFmpeg documentation](https://ffmpeg.org/ffmpeg.html).

The editor uses [Streamlit sliders](https://docs.streamlit.io/develop/api-reference/widgets/st.slider) and shared [FFmpeg composition filters](https://ffmpeg.org/ffmpeg-filters.html). Tests compare actual 1080 × 1920 previews and encoded frames at multiple layout ratios, verify independent controls and overlay timing, force hardware failure to exercise CPU fallback, and exercise save/reset/preset/reopen flows with Streamlit AppTest.
