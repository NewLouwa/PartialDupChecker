# Partial Duplicate Checker — Help

English · [Français](fr/HELP.md)

## Language

The language follows that of the Stash interface. To change it, choose **Language → Français** or **Langue → English** in the header. This preference belongs to the current browser. It does not modify scan settings, titles, paths or API data.

## Requirements

- `ffmpeg`/`ffprobe` available to Stash.
- Python packages `requests`, `Pillow`, `numpy` (bundled in `_vendor/`, or install them).
- The plugin still loads without the Python packages — the **Check** it runs on the
  page will report anything missing.

## Quick start

1. Open **Partial Dup → Videos → Scan videos**. You may leave the tab open or return later.
2. Use **Filters** to narrow the groups. If one match satisfies the filters, the entire group remains visible. Compare the individual files.
3. **Keep** protects the chosen copy in automatic modes. Choose by duration, quality or creation date. **Manual** protects nothing.

## Understanding the results

Groups connect related videos. Two members can be linked through a third video without matching each other directly. Similarity is a review aid. It does not establish that a copy is redundant.

| Level | Meaning |
|------|---------|
| **Duplicate** | The same content end to end (a re-encode, recrop, or rewatermark). |
| **Part** | A contiguous chunk cut out of the longer video. |
| **Cut / Montage** | A partial, reordered, or spliced overlap — a compilation. |

## Review, exclusion and removal

- **Compare** synchronizes shared passages. Use J/K to navigate, C to compare, 1–9 to choose a keeper, Space to play or pause, arrows to seek five seconds and Escape to close.
- **Merge** previews changes from the source to the protected scene. Check only the fields to apply. List fields keep existing entries. Filenames stay unchanged.
- **Ignore pair** hides one link. **Ignore in this group** hides current direct links for one scene. Restore links in **History**. **Ignore selected** and **Ignore group** exclude scene IDs across future matches, including the keeper for a whole group. Use **Ignored media → Restore** to reverse a media exclusion.
- **Delete file**, the group deletion button and **Delete selected** open a review dialog. Verify each path, metadata warning and protected copy. Uncheck files to keep. The total is an estimate.
- **Trash** is temporary storage. Restore returns the file to its original path. Scan the folder in Stash to import it again. The original Stash record and metadata are lost. Emptying trash or deleting with trash disabled permanently removes files.
- **Images** offers three distance filters. Exact requires equal hashes. Strict allows distance up to two. Normal uses the configured threshold. Gallery creation is optional and changes the library when enabled.

## Pause and resume

Choose **Pause** and wait for the saved status. A full video scan releases the Stash queue once paused. During confirmation the checkpoint includes pending pairs, the cursor, existing results and decoded fingerprints. Resume skips removed or changed files and ignored matches. Earlier phases can repeat enumeration and matching while reusing unchanged indexed scenes. Clear your selection before resuming. Keep the plugin index on persistent local storage.

## Scanning

- The initial scan runs as a Stash task, so closing the tab won't stop it.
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

## Scheduled cleanup

Open **Trash** and set the retention period to 1–3650 days. Setting it to 0 disables automatic expiry. The setting is shared by the server. Review existing dates before enabling cleanup. The timer starts at the original move time and counts full 24-hour days.

From the installed plugin folder, run this preview as the Stash user in the same environment, with the same `PDC_DB` or temporary directory. Replace `/data` with the absolute library root containing `.dupchecker-trash`. Use the container path in Docker.

```sh
python3 pdc_retention.py --root /data
```

Check `days`, `eligible` and `protected`. A preview always reports zero removals. Check that the selected database and library root match your installation. Run one job per library root.

**Permanent deletion** requires adding `--apply`. Schedule the following command hourly with cron or your system scheduler only after verifying the preview. Replace the example paths and run inside the same environment as Stash.

```sh
python3 /path/to/partial_dup_checker/pdc_retention.py --root /data --apply
```

The job defers while a scan is running or parked. It skips unconfirmed records, files outside the selected trash directory and changed file identities. Check the scheduler logs for `busy`, `protected` and `removed`. A due file remains in trash until a successful cleanup.

## Targeted retries

Clips shorter than the sampling interval contribute their first frame. One frame alone cannot confirm a match in deep confirmation. The default minimum timeout is 600 s. Longer videos get 30 s plus a quarter of their duration, capped at 7,200 s unless the configured minimum is higher.

After three successful decodes, the estimate weights remaining files by duration and excludes cached scenes. It excludes final result publication. After confirmation finishes, open **Unverified pairs** and choose **Retry** or **Retry all failed files**. A retry may decode both files in the pair. Ignored, changed and already applied pairs are protected. Reasons inferred from older logs may be approximate.

## Adaptive acceleration

In **Settings → Video scan → Adaptive acceleration**, choose **Auto**, **Adaptive CPU only** or **Off**. Auto is the default. It attempts hardware decoding when a compatible device is visible and falls back to CPU if the driver rejects a file and time remains.

On Linux the plugin checks load, free memory, resource pressure and Docker limits between decodes. It can process two uncached files from the same pair concurrently with at least six available CPUs, 3 GiB free and low load. Off keeps standard FFmpeg behavior. Speed shows seconds of video decoded per elapsed second and varies by file.

GPU decoding requires FFmpeg with VAAPI or CUDA, a visible Linux render node or NVIDIA device, and working drivers inside Stash. The plugin never changes Docker settings or permissions. Formats incompatible with NV12 download use the CPU. Fingerprints and comparisons stay on the CPU. Performance settings do not change checkpoint signatures.

### Remote NVIDIA GPU (optional)

In **Settings → Video scan → Adaptive acceleration**, select **Remote NVIDIA GPU** only after connecting a worker. Auto is unchanged. The worker runs FFmpeg with CUDA hardware frames, samples on the GPU, then scales and hashes on its CPU. The plugin keeps the index, comparisons and trash on the Stash side. Do not mount the Stash database, plugin directory or API key on the worker.

1. On a private NVIDIA Docker host with the NVIDIA Container Toolkit, use the source checkout. Set `PDC_BIND_IP` to the private interface, `PDC_MEDIA` to one shared media root and `PDC_SERVER_TLS` to a directory with `ca.crt`, `server.crt` and `server.key`. Use a dedicated CA, a server certificate valid for the worker DNS name and a dedicated client certificate. Keep the CA key offline. Grant read access to the container user (default UID/GID 65534, adjustable via `PDC_UID` and `PDC_GID`). Restrict TCP 9443 to the Stash host.
2. Run `docker compose -f remote/compose.yaml up -d --build` from the repository root. The media and certificate mounts are read-only. Only one request runs at a time. The worker declines new jobs at 65% GPU load, 50% decoder load or below 1 GiB free GPU memory. These are admission checks, not reservations.
3. In the Stash container set `PDC_REMOTE_URL=https://gpu.example.internal:9443`, `PDC_REMOTE_ROOT=/data` and `PDC_REMOTE_TLS=/run/pdc-client`. Mount a dedicated read-only client directory containing `ca.crt`, `client.crt` and `client.key`. The two media roots must expose identical relative paths. Apply container environment changes during a maintenance window.
4. Save the remote mode in DupChecker. The client sends a relative name, size, sampled file digest, duration, interval and timeout over mutual TLS. It receives 64-bit hashes only. The sampled digest checks for mapping mistakes, not full file integrity. Unsupported formats, inaccessible paths, busy workers and connection failures use the local CPU within the remaining decode timeout. A failure suppresses remote attempts for 30 seconds in the same worker. Files outside the mapped root stay local.
5. For rollback, select **Adaptive CPU only** or **Auto**. After any active request finishes, stop the optional worker with `docker compose -f remote/compose.yaml down`. No index conversion is needed.

The worker builds FFmpeg 8.0.1 with NVDEC for H.264 and HEVC, targeting 8-bit NV12. Other codecs and pixel formats, including 10-bit inputs, may fall back to CPU. The build downloads checksum-pinned sources and requires an NVIDIA driver compatible with Video Codec SDK 13. Match the Stash FFmpeg version and compare fingerprints on representative clips before enabling remote processing with an existing index. Different decoder builds can change duplicate classifications.

**Remote GPU for HEVC only** checks the first video stream with FFprobe. Other codecs and unknown formats stay on the adaptive CPU path. The full remote option attempts all supported containers.

### Remote GPU media access

For Stash running with its default home directory, you can skip the three environment variables. Put `ca.crt`, `client.crt`, `client.key` and a private `client.json` containing `{"url":"https://gpu.example.internal:9443","root":"/data"}` in `~/.stash/plugin-data/partial_dup_checker/remote/` inside the Stash container. Restrict access to the Stash account. Keep these files outside the plugin package. If any of the three environment variables is set, all three are required.

In **Settings → Video scan**, both remote acceleration options use the same access selector.

- **Internal** (default) uses the read-only share described above. No video is uploaded. A missing or mismatched file falls back to local CPU.
- **Encrypted temporary transfer** is opt-in. The client sends one whole file over mutual TLS after the worker accepts its size. The worker receives a generic filename and removes the temporary file after processing or failure. For transfer-only setups omit `PDC_MEDIA` and use an empty `remote/empty` directory. Keep `PDC_REMOTE_ROOT` on Stash to restrict eligible files.

Compose uses a temporary filesystem with a 1 GiB per-file limit. Larger files stay local. To raise the limit, set `PDC_TRANSFER_MIB`, `PDC_TMP_SIZE` and `PDC_MEMORY` together, leaving room for decoding. Set `PDC_TRANSFER_MIB=0` to reject all transfers. The time budget includes upload. Use a private, trusted worker in either mode.
