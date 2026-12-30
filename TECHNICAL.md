# PartialDupChecker — technical notes

English · [Français](fr/TECHNICAL.md)

## Pipeline

```
enumerate scenes (GraphQL findScenes)
   → fingerprint each scene into an ordered pHash timeline
       fast: fetch sprite sheet + VTT over HTTP, crop each cell, pHash
       deep: ffmpeg samples 1 frame/interval → 32x32 gray → pHash
   → index segments + LSH bands (SQLite)
   → candidate scene pairs (shared band buckets)
   → align each pair (diagonal seed-and-extend) → matched runs
   → classify (coverage / contiguity / order) → Duplicate / Part / Cut / none
   → persist groups; UI reads them; opt-in apply writes tags/markers
```

## Perceptual hash

`_phash_from_gray32` — 64-bit DCT pHash. Resize to 32×32 grayscale, apply a 2-D
DCT (`D @ img @ D.Tᵀ` with a cached cosine basis `_dct_matrix`; per-axis scale
factors are omitted because we threshold against the median, so scaling can't
change the bits — this matches `imagehash.phash` without a scipy dependency),
take the top-left 8×8 block, and set each bit to `coeff > median`. Compared with
Hamming distance (`int.bit_count`). The deep pass pipes raw `gray` frames straight
from ffmpeg (`fps=1/N,scale=32:32,format=gray`, `-f rawvideo`), so no temp files
and no Pillow are needed for decoding.

## Index (SQLite, `PDC_DB` or `<tmp>/.partialdup.sqlite`)

- `scenes(scene_id, file_hash, title, path, duration, n_segments, mode, indexed_at)`
  — skip re-indexing when `file_hash` + `mode` are unchanged.
- `segments(scene_id, idx, t_seconds, phash)` — the ordered timeline. pHashes are
  stored signed (`_u2s`/`_s2u`) because SQLite INTEGER rejects values ≥ 2⁶³.
- `hash_bands(band_no, band_val, scene_id, idx)` + index on `(band_no, band_val)` —
  each 64-bit hash split into `band_count` equal sub-words (default 4×16 bits) for
  LSH candidate retrieval.
- `groups(level, scene_a, scene_b, confidence, coverage_a, coverage_b, runs_json,
  applied, …)` — detected relationships (`scene_a` = the longer/containing scene).

## Candidate retrieval

`_candidate_pairs` buckets every segment by `(band_no, band_val)`. Segments in the
same bucket are near-duplicates; over-popular buckets (blank/black frames) above
`max_bucket` are skipped as non-discriminative. A scene pair is shortlisted when it
shares ≥ `min_candidate_segs` band-matched segments. Band recall only needs to
surface the *pair* — the exact matched segments are recovered by direct-Hamming
alignment, so 4×16 bands (good precision) is fine.

## Alignment

`_align_hashes` seeds matches via B's band buckets, verifies each with direct
Hamming (≤ `segment_hamming`, default 8), then groups seeds by **diagonal**
(`i − j`): a contiguous copy is a run along one diagonal; reordered/spliced montage
pieces fall on different diagonals. Small gaps (`gap_tol`) inside a run are
tolerated. `_select_runs` then greedily keeps the longest, lowest-Hamming runs that
don't overlap in B, so repetitive content yields a clean minimal set of matched
regions (and a meaningful run count) instead of dozens of overlapping ones.

## Classification (`_classify`, all thresholds tunable)

From the selected runs: `coverage_a`, `coverage_b` (distinct matched fraction of
each), `frac_longest_b` (longest single run / len B), `n_sig_runs`, `order_preserved`.

- **DUPLICATE** — `coverage_b ≥ dup_min_coverage` **and** `coverage_a ≥ dup_min_coverage`.
- **PART** — `frac_longest_b ≥ part_min_coverage` (the shorter scene is essentially
  one contiguous chunk of the longer).
- **CUT** — `coverage_b ≥ cut_min_coverage` with ≥ 1 significant run (partial /
  reordered / spliced).
- else **none**.

## Config keys (`get_config` / `set_config`)

`mode` (fast|deep|hybrid), `deep_interval_s`, `segment_hamming`, `band_count`,
`min_candidate_segs`, `min_run_segs`, `gap_tol`, `max_bucket`,
`dup_min_coverage`, `part_min_coverage`, `cut_min_coverage`,
`ffmpeg_path`, `ffprobe_path`.

## Backend actions (`interface: raw`, dispatch on `args["action"]`)

`check`, `scan`, `scan_status`, `results`, `apply`, `reset`, `get_config`,
`set_config`, and `__worker` (the detached worker). Each prints
`{"output":…, "error":…}`; `runPluginOperation` returns `output` directly and turns
a non-null `error` into a GraphQL error. The scan spawns a **detached** worker
(Windows `DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP`, POSIX `start_new_session`)
that survives client disconnect and writes progress to the DB `meta` table.
`reset` is an escape hatch that clears a stuck `running` status (e.g. if a worker
was killed abnormally and its PID was later reused); the UI surfaces a "Reset stuck
scan" button when the status says running but the worker PID is no longer alive.

Since v0.12.0 the plugin's own page starts scans via `runPluginTask` against the
`task_scan`/`task_scan_images` actions (yml `tasks:` block) instead of `scan`/
`scan_images`, so Stash's Job Queue tracks and can `stopJob` them; `_worker_loop`/
`_worker_loop_images` set `worker_pid = os.getpid()` regardless of which path
invoked them, so `scan_status` polling and the stuck-scan recovery above are
unaffected either way. The `scan`/`scan_images`/`__worker` detached-worker actions
remain for direct API use but are no longer called by the bundled UI.

The DB opens in **WAL** mode with a 30 s `busy_timeout` so the long-running worker's
writes don't block the request process's reads. WAL needs a local filesystem — keep
`PDC_DB` on local disk (not an NFS mount); the default `<tmp>/.partialdup.sqlite`
is fine as long as `TMPDIR`/temp is local.

## Known limitations / scaling

- Sprite (fast) granularity is ~30 s, so the fast pass alone misses short cuts —
  hybrid deep-confirms candidates to recover them.
- `_candidate_pairs` is in-memory; for very large libraries the bucket map and
  pairwise accumulation grow — `max_bucket` bounds the worst case but a future
  version should push candidate counting into SQL / shard the index.
- Audio fingerprinting (Chromaprint) is intentionally not used yet — montages
  often replace audio, which would cause false negatives.

## Local video review checks

Run from the repository root with PDC_FFMPEG pointing to FFmpeg with libvpx.
Use an isolated Python environment with the plugin dependencies and requests.

- python -m unittest test_partialdup
- python check_worker.py (local HTTP fixture, synthetic media, detached worker)
- node --check partialdup.js
- node check_ui.cjs (Edge, playwright-core 1.52, React and react-dom 18.3.1
  provided via NODE_PATH or node_modules, mocked GraphQL and Bootstrap)

The browser test runs offline with synthetic streams. Validate the installed
Stash player's codec support, authentication and responsive styles separately.

## 0.18.1 checkpoints and localization

A full video scan commits the parked status and `full_checkpoint` in one plugin SQLite transaction. During confirmation the plan stores the ordered candidates, file identities, cursor, results, elapsed time and decoded cache. The task then returns. The explicit resume request starts a detached worker, checks the configuration and validates file identities. Earlier phases reuse indexed data and may repeat candidate selection. Confirmation-only jobs use the independent `.reconfirm.sqlite` file.

The header stores `en` or `fr` under `partial_dup_checker.language` in local storage. Until one is stored, it follows the Stash interface language (French or English) and remains usable in memory when storage is blocked. Translate UI literals only. Keep GraphQL operations, task names, stored codes and media data stable.

For the browser regression suite, provide Playwright Core, React and React DOM with their UMD builds and run `node check_ui.cjs`. Edge is the default. Set `PDC_BROWSER_PATH` to a Chromium executable to select a different local browser. The test uses mocked GraphQL and a synthetic FFmpeg clip.
