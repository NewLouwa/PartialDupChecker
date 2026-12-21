# Partial Duplicate Checker for Stash

**English** · [Français](fr/README.md) · [User guide](HELP.md) · [Release notes](CHANGELOG.md)

Find clips inside longer videos, compare different edits side by side, and review similar images. DupChecker works alongside Stash’s built-in duplicate checker. It samples video frames along a timeline so you can jump to the passages two scenes share.

**New in 0.20.0** · In **Settings → Video scan → Adaptive acceleration**, choose **Auto**, **Adaptive CPU only** or **Off**. Auto is the default. It attempts hardware decoding when a compatible device is visible and falls back to CPU if the driver rejects a file and time remains.

![Three sample videos with filters expanded and thumbnails hidden](docs/images/review-en.png)

*Stash 0.32.1 in Docker with simulated data and thumbnails masked for this demo.*

<details>
<summary>Watch the filters and trash demo</summary>

![Opening filters, setting a 90% threshold and checking the days remaining in the trash](docs/images/demo-en.gif)

</details>

## What does a match mean?

| Result | Example | What to check |
| --- | --- | --- |
| **Duplicate** | Two encodes cover the same video from start to finish. | Compare picture quality, audio tracks and subtitles. |
| **Part / Contains** | A four-minute clip matches minutes 12–16 of a longer scene. | Play both boundaries to check for a different intro or ending. |
| **Cut / Montage** | A compilation reuses passages from several videos. | Check for unique footage between the shared passages. |

A group can connect A to B and B to C even when A and C share no footage. **Compare each file with the copy you intend to keep.**

## Install in Stash

Keep the existing NewLouwa source path and use **Installed Plugins** for updates. Wait for active scans to finish.

1. Open **Settings → Plugins → Available Plugins → Add Source**.
2. Enter `NewLouwa` as the name and `newlouwa` as the local path. Paste this raw address into **Source URL**.

   ```text
   https://newlouwa.github.io/Stash-Plugins/index.yml
   ```

3. Select **Partial Duplicate Checker**, click **Install**, then refresh the page. Open **Partial Dup** in the navigation menu.
4. For French, choose **Language → Français**. The browser remembers the choice for this Stash instance.

Run Python 3, FFmpeg and FFprobe in the same environment as Stash. For Docker, check inside the container. Python needs `requests`, `Pillow` and `numpy`. The plugin package includes a NumPy fallback for Alpine x86-64 with CPython 3.12. See [platform and package details](SOURCE.md).

<details>
<summary>Manual installation and persistent storage</summary>

From a checkout, use `./install.ps1` on Windows or `./install.sh /path/to/plugins` on Linux or macOS. Alternatively, copy the plugin folder to `plugins/partial_dup_checker/`. Choose **Reload Plugins** in Stash and refresh the browser.

For a standard Python environment, install dependencies with `python3 -m pip install requests Pillow numpy`. If FFmpeg or FFprobe is outside the executable search path, set its path in the plugin settings.

Set `PDC_DB` to an absolute SQLite file on persistent local storage before the first scan. Otherwise the index uses the temporary directory. Keep the adjacent `.trash` registry with the database. If you already have an index, preserve both before changing paths.

</details>

## Review your first group

1. Start **Videos → Scan videos**. The default **Hybrid** mode uses Stash sprites to find candidates and FFmpeg to confirm shared passages. Later scans reuse unchanged fingerprints. **Confirm only** revisits an existing index.
2. Choose **Compare** to synchronize playback. Use **Keep** to protect a copy. In **Manual** mode no file is protected automatically.
3. For an unwanted match, choose **Ignore pair**. For a scene you want excluded across scans, use **Ignore selected**. Reverse these choices in **History** or **Ignored media**.
4. To keep metadata, preview **Merge** and select the fields to transfer. **Delete selected** opens a final review of paths and protected copies.

For a long scan, click **Pause** and wait for **Checkpoint saved**. Clear any selection before resuming confirmation. For photos, open **Images** and check the gallery option before scanning. Enabling it allows the scan to create galleries.

## Trash and recovery

> [!WARNING]
> Restoring a file recovers its original path and contents only. Stash removes the scene or image record and its metadata. Rescan the folder after restoring. Emptying trash, scheduled purges and deletion with trash disabled are permanent.

| Goal | Action |
| --- | --- |
| Keep files until you empty trash yourself | Leave **Use temporary trash** enabled and set retention to **0**. This is the default for new installs. |
| Keep files for 30 days | Open **Trash**, enter **30** and save. Review the dates, then [test and schedule the cleanup](HELP.md#scheduled-cleanup). |
| Recover a file | Open **Trash → Restore file** before the purge runs, then scan its folder. |

The countdown starts when the file enters trash. **Changing the period also affects existing files.** Shortening it can make older items eligible at the next scheduled check.

![Trash with 30-day retention and expiry dates for three sample files](docs/images/trash-en.png)

[Review shortcuts and scan modes](HELP.md) · [Packaging](SOURCE.md) · [Algorithm and index](TECHNICAL.md) · [Changelog](CHANGELOG.md)
