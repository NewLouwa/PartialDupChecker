# Partial Duplicate Checker — Help

## Overview

Partial Duplicate Checker finds duplicates that Stash's built-in checker **can't**
see. The built-in checker compares one hash of the *whole* file, so it only catches
near-identical full videos. This plugin builds a fingerprint *timeline* of each video,
so it also finds **clips, cuts, and montages** taken from videos you already have.

It runs **alongside** the built-in checker and **never changes your library** unless
you explicitly delete or tag something.

## Requirements

- `ffmpeg`/`ffprobe` available to Stash.
- Python packages `requests`, `Pillow`, `numpy` (bundled in `_vendor/`, or install them).
- The plugin still loads without the Python packages — the **Check** it runs on the
  page will report anything missing.

## Quick start

1. Open **Partial Dup** from the navigation menu (or the clone icon in the top bar).
2. Click **Scan library**. The scan fingerprints every scene and finds matches. It runs
   in the background, so you can leave the page — progress is shown when you return.
3. Results appear as **boxes**. Each box is one longer video (kept) with the shorter
   clips/duplicates of it listed underneath.
4. Tick the clips you want to remove, then click **Delete N file(s)** and confirm.

## Understanding the results

Each box groups everything related to **one longest video**:

- The video at the top is marked **KEEP · longest** — the most complete copy.
- Below it are the matching shorter scenes, each labelled with a level:

| Level | Meaning |
|------|---------|
| **Duplicate** | The same content end to end (a re-encode, recrop, or rewatermark). |
| **Part** | A contiguous chunk cut out of the longer video. |
| **Cut / Montage** | A partial, reordered, or spliced overlap — a compilation. |

Each clip also shows the **match %** (how much of that clip was found in the longer
video) and the **time range** where it matched.

Use the **All / Duplicate / Part / Cut-Montage** tabs to filter boxes by the kind of
match they contain.

## Deleting duplicates

- Tick the clips you want to remove. The longest video in each box is **not**
  selectable, so you can't delete the copy you're keeping by accident.
- A bar appears: **Delete N file(s)**. It asks for confirmation, then deletes those
  scenes **and their files from disk** (this cannot be undone) and removes them from
  the results.
- Want to keep a different copy instead? Delete the long one from Stash directly; the
  box re-clusters on the next scan.

## Scanning

- The scan runs in a detached background worker, so closing the tab won't stop it.
- The **first** scan is the slowest (it fingerprints everything). Re-scans skip scenes
  whose file hasn't changed, so they're much faster.
- Modes (advanced): **fast** reuses Stash's sprite thumbnails (quick, coarse),
  **deep** decodes each video with ffmpeg (accurate, slow), **hybrid** (default) does a
  fast pass then confirms the strongest matches with ffmpeg within a time budget.
  Set Hybrid deep time budget to 0 to remove the overall timeout. The default
  is 900 seconds. Normal scans still honor scene, pair and per-file limits.

## Tuning (false positives / missed matches)

Because it compares image fingerprints, very similar-looking videos can occasionally be
matched even when they're different. The matcher is tunable (via the `set_config`
operation):

- `segment_hamming` — lower = stricter per-frame match (fewer coincidences).
- `cut_min_coverage` — raise to require more overlap before calling something a Cut.
- `min_match_seconds` — require a longer shared run; the single best lever against
  scattered coincidental matches.
- `min_candidate_segs`, `top_k_candidates`, `max_candidate_pairs` — bound how many pairs
  are compared on a large library.

After changing thresholds, run a scan again (it re-matches the existing index — no
re-fingerprinting needed).

## FAQ

**Does it change my library?** No. Scanning only reads. Tags, markers, and deletes
happen only when you click them.

**Why isn't it a tab inside the built-in Duplicate Checker page?** Stash 0.31 doesn't
allow plugins to patch that page, so this lives as its own page in the nav instead.

**A video I expected is missing.** It may have no generated sprite and an unreadable
file, or it shares too little to pass the match threshold. The plugin log lists scenes
it couldn't index.

## Troubleshooting

- **Progress**: after indexing, candidate generation makes two passes over the
  usable scenes. Pair comparison and optional deep confirmation follow. Confirmation
  may stop at the configured budget. Unconfirmed fast matches still need review.
- **Interrupted scan**: start another scan to reuse indexed scenes. Comparison
  starts again. Previous video results stay visible until the new set commits.
- **Skipped scenes**: expand the error summary to open individual scenes. Check the
  mounted file path and regenerate missing sprites/VTT in Stash. Missing previews
  trigger FFmpeg fallback when available. Previous failures are retried.
- **Check reports a missing dependency**: install `requests` / `Pillow` / `numpy` for
  the Python that runs the plugin (or use the bundled `_vendor/`).
- **Unrelated videos matched**: tighten the thresholds above and re-scan.

## Confirm again without re-indexing (CLI)

Back up the plugin index first. Stop other scans and avoid library edits.
Run from the plugin directory in the same environment as Stash. Set PDC_DB
to the existing plugin index, not the Stash database. Prepare active.json
as a JSON array of current, successfully indexed scene IDs, e.g. [12, 35, 82].
Use a new private checkpoint path for each job.

    python reconfirm.py active.json checkpoint.sqlite

This hybrid-mode command uses the existing fingerprints to shortlist candidates.
It confirms unapplied matches and cross-mode candidates without the overall
time, deep-scene or deep-pair caps. The shortlist limits and FFmpeg timeout
per file still apply. Use PDC_FFMPEG if FFmpeg is outside PATH. The CLI uses
the plugin index settings and defaults, without querying native Stash settings.

Repeat the same command after interruption. The checkpoint stores fingerprints
and pair results on disk. Changed index snapshots or settings require a fresh
checkpoint. Failed decodes keep earlier matches. Results publish together at
the end. No video is edited or deleted.

## Video review controls (0.16 preview)

- **Confirm only** checks current scene IDs and file signatures against the
  existing hybrid index. It does not rebuild fingerprints for the whole library.
  It starts a fresh checkpoint. Use **Resume checkpoint** after interruption
  to reuse completed work from the same UI job. Avoid changing settings mid-job.
- **Pause** waits for the next progress checkpoint. The current FFmpeg operation
  may still run. **Resume** continues the same worker. Keep the server running.
- **Preview** is read-only. It refreshes every 20 processed pairs or at the first
  completed pair after five minutes. It includes successful matches only.
  Review the final groups before selecting files for deletion.
- **Compare** plays a directly matched pair, starting at each file's own
  matched timestamp. Choose a passage, play or seek together. The second player
  is muted. Playback requires browser-compatible Stash streams.
- Potential savings count the logical sizes of distinct file IDs excluding the
  protected copy. Selection totals cover the ticked files. Unknown sizes are
  flagged. Shared data, snapshots and hard links can reduce actual savings.

### Test sample and pause states

When the optional sample plugin is installed, **DupChecker Test** opens a
separate index. Choose Compare, then select a matching pair from the first
dropdown. Only direct matches have timing data. Selection and Keep are local
to the page. Deletion, metadata transfer and library scans are disabled.
Confirm only runs on indexed sample videos.

A worker marked **Paused outside Stash** is suspended by the operating system.
Its progress stays visible. Resume it from its host. The in-app Resume button
is reserved for workers paused through this interface. Expand the warning
summary for skipped scenes and the number of unverified pairs.

## Review tools in 0.17

Filter by direct match confidence, duration in minutes, total file size in GiB
and minimum resolution (shorter side of the primary file). One video on the
same matching pair must meet all file filters. Whole groups remain visible.
Changing filters clears the selection. Group selection still includes all
non-kept members. Sort by estimated savings to prioritize review. Unknown
sizes sort last. Manual mode has no protected copy or savings ranking.

Most pixels, Highest bitrate and Longest compare measured values in the group.
These labels do not measure perceived quality. Compare the passages to check.

Open Review pairs to ignore a direct match. History can restore it. Pairs are
identified by their two Stash scene IDs across scans. A third video can still
link both scenes into a common group. Removing the plugin index removes its
history and ignored pairs. History records explicit keeper picks, ignores,
restores, selective merges and video removals going forward. It stores IDs,
timestamps and field names, without copies of the metadata. It is not a backup.
Keeper picks are local to the current view.

Choose Merge on a source card. The protected video is the destination. Check
only the proposed values you want. Lists add missing entries, existing scalar
values are replaced only if selected. A changed preview must be reopened.
Applying a merge never renames or deletes files. The test sample supports
preview, local decisions and restore. Stash metadata updates are disabled there.

## P2 test build

Use Grid, List or Compact. J and K focus the next and previous group.
With a group focused, C opens comparison and 1 through 9 pick the
corresponding card as keeper. No shortcut deletes a video.

The comparison tracks show the full video durations. Click a colored
passage to jump to it. Space toggles playback, left/right move five seconds,
and Escape closes the dialog. Compare three is available when two matches
overlap on the same reference. The offset is estimated from the starts.
Ranges with substantially different lengths are excluded from three-way
alignment. Always check the content before making a decision.

The optional suggestion ranks duration first. Within 1% of the longest
duration (at most five seconds), it uses resolution, then bitrate. It
abstains when duration is unknown or the tie cannot be resolved. No file
is selected or removed by the suggestion itself.

In the sample, select an unprotected card and choose Preview removal.
Simulation hides matches in this view until Undo simulation or page reload.
Ignore a match instead persists a reversible pair decision in the sample.
During a new deep decode, FFmpeg reports the current video position.

## Review during saved confirmation pauses

When the confirmation shows Checkpoint saved, review the last published
groups. Ignore a match hides a pair until restored from History. Select
and Delete remove the chosen scenes and their files permanently after
confirmation. The test sample never allows real deletion. During a saved
pause, changed or multi-file scenes are refused. Clear the selection before
resuming. Resume confirmation reuses cached results and skips missing or
changed videos and ignored pairs. Ordinary scans and host-level suspensions
do not enable deletion. Keep your matching settings unchanged until completion.

## Video review

Delete file opens a review for one scene. Delete duplicates targets all copies except the protected video in that group. Select videos across groups and use Delete selected at the top or in the floating bar. Filters apply to groups. Review all paths and uncheck any files to retain. Manual mode protects no video. The final confirmation removes the checked scenes and their files from disk permanently.

Ignore permanently hides the Stash scene ID across matches. Ignore group includes the kept scene. Ignore selected only affects the selection. Use Ignored media and Restore to undo this decision. Ignore pair only hides a relationship and is reversible from History.
