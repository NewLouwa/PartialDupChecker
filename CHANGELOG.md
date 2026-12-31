# Changelog

English · [Français](fr/CHANGELOG.md)

All notable changes to this project are documented in this file.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 0.21.5

- Use the native menu link and keyboard navigation in Stash and Ember. Respect browser and server choices for the menu and toolbar.

## 0.21.4

- The trash takes an image or a video that has several identical files: all of them move together, or none, and **Restore** brings them all back. The files are listed before you confirm.
- Such a media is left alone when its files differ, when one also belongs to the kept copy, or when no kept copy is found on disk. This also applies with the trash off.
- Files inside an archive are never touched.
- Refusals are grouped by reason in one short sentence.

## 0.21.3

- A pause asked while **Confirm only** was still choosing its pairs kept every action on the videos locked. It now frees them at once, and **Resume** chooses the pairs again.
- While a scan runs, the page says that a pause is needed to delete, merge or ignore videos.
- A scene that holds several files shows a link to Stash instead of a **Delete file** button that the trash would refuse.

## 0.21.2

- Images and videos deleted from Stash since the scan are skipped. One missing item no longer stops the page ("image with id ... not found") or a deletion.
- The language follows that of the Stash interface until you choose one in the header.
- **Delete file** has its own place at the bottom of each video, away from **Merge**.

## 0.21.1

- The image scan has its own status. A video scan that runs or stays paused no longer hides the image duplicates or holds back a new image scan.
- The Images tab counts the pairs left to review, and shows how many images the last scan compared next to how many Stash holds.
- Images removed from Stash since the scan no longer appear in the groups.

## 0.21.0

**New in 0.21.0** · An optional [remote NVIDIA GPU](HELP.md#remote-nvidia-gpu-optional) worker decodes and fingerprints videos. Auto remains local.

## [0.20.0]

In **Settings → Video scan → Adaptive acceleration**, choose **Auto**, **Adaptive CPU only** or **Off**. Auto is the default. It attempts hardware decoding when a compatible device is visible and falls back to CPU if the driver rejects a file and time remains.

On Linux the plugin checks load, free memory, resource pressure and Docker limits between decodes. It can process two uncached files from the same pair concurrently with at least six available CPUs, 3 GiB free and low load. Off keeps standard FFmpeg behavior. Speed shows seconds of video decoded per elapsed second and varies by file.

## [0.19.0]

Confirmation estimates the remaining decode time. Expand unverified pairs to see which files failed and retry them individually.

Clips shorter than the sampling interval contribute their first frame. One frame alone cannot confirm a match in deep confirmation. The default minimum timeout is 600 s. Longer videos get 30 s plus a quarter of their duration, capped at 7,200 s unless the configured minimum is higher.

## [0.18.2]

- Show days remaining and the expiry date for confirmed files in Trash.
- Configure 0–3650 days in the English or French interface. Zero keeps manual cleanup.
- Include a dry-run cleanup helper for server scheduling. Installing the plugin alone does not schedule deletion.

## [0.18.1]

- Add English and French controls, localized help and a per-browser language preference. English is the default.
- Save paused full video confirmations and release the Stash queue. Resume checks the indexed files before continuing.
- Include linked English and French documentation in the release package.

## [0.18.0] - 2026-12-16

- Review video deletions by file, group or selection, including paths, estimated space, protected copies and metadata differences.
- Ignore a video across groups by Stash scene ID and restore it from Ignored media. Keep pair exclusions separate.
- Enable the selection toolbar while confirmation is parked.

## [0.18.0-test.2] - Test only

- Allow checkpoint review while keeping test removal simulated.
- Show matched timelines, three-way playback and per-file FFmpeg progress.
- Add layout controls, keyboard navigation and optional keeper suggestions.
- Simulate removal locally in the sample and distinguish it from ignoring a pair.

## [0.17.1] - Paused review

- Save confirmation work to disk before enabling review.
- Resume unchanged pairs from cache and omit ignored or removed matches.
- Confirm successful deletion in Stash before purging the local index.

## [0.17.0] - 2026-12-16

- Add match and file filters, estimated savings sorting and relative quality labels.
- Persist reversible ignored pairs and a paginated video decision log.
- Preview selective metadata changes and reject stale edits before applying them.
- Keep sample decisions isolated and sample metadata read-only.

## [0.16.1] - 2026-12-16

- Distinguish Linux process suspension from in-app pause and show pair progress.
- Collapse skipped scenes and failed confirmations into one expandable panel.
- Add a separate menu link and restricted operations for optional sample builds.
- Show file and direct match counts on each group.

## [0.16.0] - 2026-12-16

- Pause video jobs at progress checkpoints and run confirmation independently.
- Inspect provisional matches without changing the last committed groups.
- Use matching cards for all videos, estimate logical sizes and compare direct
  matches with synchronized playback.

## [0.15.0] - 2026-12-16

- Set the hybrid time budget to zero for unlimited confirmation time. Keep
  the 900-second default and individual FFmpeg timeouts.
- Add reconfirm.py for checkpointed, confirmation-only runs on existing indexes.

## [0.14.0] - 2026-12-16

- Bound candidate memory by scoring one scene at a time and retaining top partners.
  Resolve equal scores at the global limit by scene ID.
- Compare only successfully indexed scenes from the current library. Retry previous
  failures on each scan and continue to reuse valid cached fingerprints.
- Publish video matches in one SQLite transaction. Cancellation preserves the last
  completed result set. A new scan restarts matching from cached fingerprints.
- Separate image and video progress, show FFmpeg fallback and shortlist progress,
  surface interrupted workers and list up to 100 failed scene IDs with reasons.

## [0.13.0] - 2026-07-11

### Added
- **Batched rendering of groups**: the cluster list (videos and images) now
  shows 25 groups at a time with "Load N more" / "Show all" at the bottom,
  instead of mounting every group up front. On a library with thousands of
  matches this keeps the page responsive - previously a large scan could make
  the page sluggish enough to look like scanning had stalled or skipped most
  of the library, when it was really just the render. Switching media, tab,
  or the image match filter resets back to the first batch.

## [0.12.1] - 2026-07-10

### Fixed
- **Meta button rename failing** with "must specify destination folder or
  path" (Stash's `moveFiles` requires a destination folder even for a
  same-folder rename - it was only sent `destination_basename`). Now fetches
  the kept file's `parent_folder.id` and passes it as `destination_folder_id`
  so the file is renamed in place instead.

## [0.12.0] - 2026-07-10

### Changed
- **Scans now run as native Stash Tasks, tracked in Stash's own Job Queue.**
  The plugin's own Scan button starts the scan via `runPluginTask` against
  the same tasks Settings > Tasks already exposes, instead of a
  plugin-private detached worker - so a scan started from this page shows
  up in Stash's Job Queue (bell icon) with its own progress and completion
  notification, exactly like starting it from Settings > Tasks.

### Added
- **Cancel scan button**, shown while a scan is running: stops the job via
  `stopJob`. If the page was reloaded and the job id was lost, it's
  recovered by matching the task's name in Stash's Job Queue. Cancelling
  keeps whatever was already indexed - a later scan resumes from there.

## [0.11.0] - 2026-07-10

### Added
- **Images: keep modes** like videos - Largest (default), Newest, Oldest
  (created date) or Manual (free selection: every tile, the largest
  included, gets a checkbox; per-cluster delete buttons hide since there is
  no keeper rule). Per-tile Keep buttons override the mode per group.
- **Images: Match filter** (Normal / Strict / Exact) applied at view time
  over the stored pairs - Exact shows identical-phash groups only (tiles get
  a red "exact" badge), Strict means distance <= 2, Normal the configured
  threshold. Switching is instant, no re-scan.
- **Images: global "Select all duplicates (N)"** following the active keep
  mode, next to the existing Delete-all button (both hidden in Manual).

### Fixed
- **Image duplicate threshold now applies without a re-scan**: clusters are
  filtered by the CURRENT `image_dup_hamming` (and the Match filter) at view
  time, instead of showing whatever the last scan stored. Note: raising the
  threshold beyond the last scan's value still needs a re-scan.
- Scene info fetch (dates/quality) retries a couple of times when Stash's
  database is briefly locked during a scan, instead of silently giving up.
- Picking an image keeper now also unticks it from the delete selection
  (same protection videos already had).

### Changed
- The confusing gallery "dry-run" toggle is now an explicit ON/OFF switch:
  "Group similar images into galleries" (OFF = scan only reports).

## [0.10.0] - 2026-07-10

### Added
- **Keep mode "Best quality"** (videos): keeps the highest-quality file of
  each group - resolution first, bitrate then file size as tiebreaks
  (fetched live from Stash). Resolution now shows next to the duration and
  date on every row.
- **Meta button on every row** (auto modes): copies that file's metadata -
  title, details, date, studio, performers, tags, URLs, rating - onto the
  KEEP file and renames the KEEP file after the source (extension kept).
  Performers/tags/URLs are merged, the rest overwrites; one confirmation per
  click, backed by a new `transfer_metadata` action. The plugin's own index
  is synced so the list shows the new name without a re-scan.

## [0.9.0] - 2026-07-10

### Changed
- **Manual mode is now true free selection**: no protected keeper - every
  file of every group, the longest included, gets a checkbox (this is what
  Manual was always meant to be). The group header shows "MANUAL - free
  selection" and per-row Keep buttons are hidden in this mode. The delete
  confirmation says exactly what will happen.

### Added
- **"Select all duplicates (N)" button** in the Keep bar: one click ticks
  every non-kept file of every visible group, following the active keep
  mode (Longest/Newest/Oldest, including per-group Keep overrides). Not
  shown in Manual mode, which has no keeper rule.

## [0.8.0] - 2026-07-10

### Added
- **"Top bar access" native setting** (Settings > Plugins): choose server-wide
  how the plugin appears in the top bar - `both` (menu entry + right-side
  icon), `menu`, or `icon`. The per-browser Navbar option in the in-page
  panel now overrides it, with a new "Follow Settings > Plugins" choice
  (showing the current server value) to hand control back.

## [0.7.0] - 2026-07-10

### Added
- **Native plugin settings** (Stash Settings > Plugins page): FFmpeg paths and
  decode timeout, image duplicate/similar thresholds, min cluster size, and
  gallery prefix / max-per-scan now live there (yml `settings:` block). The
  backend reads them via GraphQL at config resolution; a value set there wins
  over the same key saved from the in-page panel, and unset values fall back
  as before. Works in both the request process and the detached scan worker.
- **Help rewritten with per-parameter detail**: what each video-scan tunable,
  match threshold, performance cap and image/gallery knob does, its default,
  and when to raise or lower it.

### Changed
- The in-page Settings panel now covers only the video-scan tunables; the
  FFmpeg and Images groups moved to the native plugin page (linked from the
  panel note).

## [0.6.0] - 2026-07-10

### Added
- **Navbar display option** (Settings > "Navbar (this browser)"): show the
  plugin as the full menu entry (icon + "Partial Dup"), as the right-side
  shortcut icon, or both (default). Stored per browser in localStorage;
  applies on the next navigation or page reload.

## [0.5.1] - 2026-07-10

### Changed
- Keep Newest/Oldest now rank by the scene's **created date** in Stash
  (`created_at`), not the file modification time; `mod_time` remains only a
  fallback when `created_at` is missing.

## [0.5.0] - 2026-07-10

### Added
- **Settings panel** (toolbar button) exposing the backend tunables that were
  previously reachable only via the `set_config` API: scan mode
  (hybrid / fast / deep), deep sampling interval, minimum match length,
  segment similarity, per-level match thresholds (Duplicate / Part / Cut),
  performance caps (candidates, deep budgets), ffmpeg/ffprobe paths and
  timeout, and the image/gallery knobs (hamming thresholds, min cluster
  size, gallery prefix, max created per scan). Changes apply to the next
  scan; a note in the panel says so.
- **Reset defaults** button backed by a new `reset_config` plugin action
  (drops every saved override), with a unit test.

## [0.4.0] - 2026-07-10

### Added
- **Videos: four keep modes.** A "Keep:" bar above the video groups picks the
  keeper of every group at once: **Longest** (default), **Newest**, **Oldest**
  (both by file date, fetched live from Stash - no re-scan needed), or
  **Manual** (decide group by group). The per-row green **Keep** button still
  works in every mode as a per-group override ("KEEP - your pick").
- File date shown next to the duration on every row, so you can see what
  Newest/Oldest will pick.
- Safety net: the delete action re-checks the current keepers and never
  deletes one, even if the selection got stale while switching modes.

### Changed
- Switching keep mode clears manual picks and the delete selection (keepers
  are re-derived, so a stale selection could have pointed at a new keeper).

## [0.3.0] - 2026-07-10

### Added
- **Videos: pick which copy to keep.** Every row in a video cluster now has a
  green **Keep** button (same UX as images). The chosen keeper moves to the
  cluster header ("KEEP - your pick"), and the previous longest video drops
  into the list with a checkbox, so it can be selected and deleted like any
  other match. The demoted original keeps a green "Longest" badge.
- "select all" now selects every item in the cluster except the current
  keeper (the original parent included, when it is no longer the keeper).
- Choosing a keeper automatically removes it from the delete selection, so
  the kept copy can never be deleted.

### Fixed
- After deleting a cluster's parent, the group no longer lingers with a ghost
  parent: the chosen keeper (or the first survivor) is promoted to the head
  of the cluster. This also fixes the same issue in image mode.

## [0.2.0] - 2026-06-23

### Added
- Image mode: near-duplicate clusters with per-cluster keeper pick,
  per-cluster delete and a delete-all-duplicates button.
- Auto-collect visually-similar images into Stash galleries (dry-run by
  default), with "ignore images already in a gallery" and per-gallery
  exclusions.
- Native Stash Tasks integration (progress bar + completion notification).

### Fixed
- VideoCard crash (temporal dead zone: `r` referenced in its own
  initializer).
