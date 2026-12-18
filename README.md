# Partial Duplicate Checker

English · [Français](fr/README.md)

A Stash plugin that finds the duplicates Stash's built-in checker **can't** —
clips cut out of longer scenes, montages, and re-edits — and sorts them into
three levels. It runs **alongside** the native duplicate checker, never replaces it.

## Why

Stash stores **one perceptual hash per video file** and compares whole files, so
its built-in finder only catches near-identical *full* videos. It is blind to:

- a short clip **cut** out of a longer scene you already have,
- the longer scene that **contains** a clip,
- a **montage / compilation** spliced together from one or more library videos.

Partial Duplicate Checker builds a **per-scene hash timeline** instead of a single
hash, so it can localize *which parts* of two scenes overlap.

## The three levels

| Level | Meaning |
|------|---------|
| **Duplicate** | Same content end-to-end (re-encode, recrop, rewatermark) — a different file with a different whole-file phash, so the native checker misses it. |
| **Part / Contains** | One scene is a contiguous chunk of a longer one (a clip cut from a full scene, or the full scene that contains it). |
| **Cut / Montage** | Partial, reordered, or spliced overlap — a compilation assembled from one or more library videos. |

## Install

### Option A - plugin source (recommended)

Install and update through Stash's plugin manager, like community plugins.

In Stash: **Settings ▸ Plugins ▸ Available Plugins ▸ Add Source**, then enter:

| Field | Value |
|---|---|
| Name | `PartialDup` |
| Source URL | `https://raw.githubusercontent.com/NewLouwa/PartialDupChecker/source/index.yml` |
| Local Path | `partialdup` |

Then tick **Partial Duplicate Checker** under the new source and click **Install**.
Updates show up in **Installed Plugins** whenever a new build is published.

> ⚠️ **The Source URL must be exactly the `raw.githubusercontent.com/…/source/index.yml`
> URL above** — with `/source/` (the branch) in the path. Do **not** paste the repo
> page (`github.com/NewLouwa/PartialDupChecker`) or a `/blob/` link: Stash would
> fetch an HTML page and fail with
> `yaml: line 35: mapping values are not allowed in this context`.

Dependencies on the Stash host: `requests`, `Pillow`, `numpy`, and
`ffmpeg`/`ffprobe` (see below). The release ZIP includes a NumPy fallback for Alpine x86-64 with CPython 3.12. See [packaging](SOURCE.md) for platform details.

### Option B - manual copy

1. Copy this folder's files into your Stash plugins directory as
   `…/plugins/partial_dup_checker/`, or run the installer:
   - Windows: `./install.ps1`
   - Linux/macOS: `./install.sh` (or `./install.sh user@host` to deploy over SSH)
2. In Stash: **Settings ▸ Plugins ▸ Reload Plugins**.

### Dependencies

`requests`, `Pillow`, `numpy`, and `ffmpeg`/`ffprobe`.
   - **Self-contained option:** run `./build_vendor.sh` (or `build_vendor.ps1`) to
     bundle the Python deps into `_vendor/`; the installers copy it along, so no
     pip/apk step is needed on the target. `_vendor/` is a *fallback* — a host that
     already has the deps installed ignores it — so the same bundle is safe on any
     platform. Defaults build musllinux/cp312 wheels for the Alpine Stash container.
   - **Or install normally:** `pip install requests pillow numpy` (Alpine:
     `apk add py3-numpy py3-pillow` + requests).
   - `ffmpeg`/`ffprobe` must be on `PATH` (or set the `ffmpeg_path`/`ffprobe_path`
     config, or `PDC_FFMPEG`/`PDC_FFPROBE` env). The lazy imports mean the plugin
     still loads and `check` works without the deps — it just reports what's missing.

## Language and review

Open **Partial Dup** and choose **Language → Français** in the header. English is the default. The choice applies immediately in this tab and is saved per browser and Stash origin when local storage is available. To switch back choose **Langue → English**. Stash task names, server diagnostics and library metadata retain their original language.

1. Select **Videos → Scan videos**. For an existing index, **Confirm only** checks indexed matches without a full scan.
2. Use **Compare** before choosing **Keep**. A group may contain different edits. **Manual** leaves every file unprotected.
3. Use **Ignore in this group** to hide current relationships or **Ignore selected** to exclude videos across scans. Restore pairs from **History** and videos from **Ignored media**.
4. Review **Merge** before removal. **Delete selected** opens a review dialog. With temporary trash enabled, only files are recoverable. Stash metadata is removed. Emptying trash or deleting with trash disabled is permanent.
5. For images, check the gallery switch. Enabling it lets the next scan create galleries.

**Pause** saves progress at a safe boundary. Wait for **Checkpoint saved** before leaving the job. During full video confirmation the saved checkpoint releases the Stash queue. Use **Resume confirmation** to continue. A cancellation does not request a checkpoint.

See the [user guide](HELP.md), [technical notes](TECHNICAL.md) and [release notes](CHANGELOG.md).

## Fingerprinting modes

Choose a mode in **Settings** before starting a new scan.

- **hybrid** (default) — fast pass over Stash's existing sprite thumbnails to
  shortlist candidate pairs, then ffmpeg-decode just those candidates for precise
  matched ranges. Best speed/accuracy on a large library.
- **fast** — sprite thumbnails only (~30 s granularity). Very fast; good for
  whole-video duplicates, misses short cuts.
- **deep** — ffmpeg-decode every scene at a fine cadence. Most accurate, slowest.

## Notes

- It **complements** Stash's built-in checker — keep using that for exact whole-file
  duplicates; use this for the partial cases it can't see.
- Re-scans are incremental: scenes whose file hash is unchanged are skipped.

See [TECHNICAL.md](TECHNICAL.md) for the algorithm, data model, and tuning knobs.
