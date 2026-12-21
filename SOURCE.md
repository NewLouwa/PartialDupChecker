# Installing via a Stash plugin source

English · [Français](fr/SOURCE.md)

This lets you install and update Partial Duplicate Checker through Stash's normal
plugin UI (Settings > Plugins > Available Plugins > Add Source), exactly like the
community plugins - instead of copying files by hand.

## Ready-made source (GitHub, recommended)

The built package is published on this repo's `source` branch. In Stash,
Settings > Plugins > **Available Plugins** > **Add Source**:

- Name: `PartialDup`
- Source URL: `https://raw.githubusercontent.com/NewLouwa/PartialDupChecker/source/index.yml`
- Local path: `partialdup`

Do NOT use the repo page or any other GitHub URL as the source - Stash needs the
raw `index.yml` above, anything else fails with a YAML parse error
("mapping values are not allowed in this context").

To publish an update: rebuild (`./build_source.sh`, or the same steps on Windows),
then commit and fast-forward the `dist/` contents to the `source` branch. The version string embeds
a build stamp so Stash offers it as an update.

### Runtime and languages

The release ZIP includes the English Markdown files and their French counterparts under `fr/`. The language selector ships inside `partialdup.js`.

The source ZIP includes the complete upstream NumPy 2.5.5 wheel contents
and license notices under _vendor for CPython 3.12 on Alpine x86-64.
Wheel SHA-256: 7fb87c4bcc73850ef433a0c42f096b010d3d3d284e9d00028bb030b43df3d078.
Host packages take precedence. Other platforms should install native NumPy.
The host also provides FFmpeg, Pillow and requests. To reproduce the bundle,
extract the verified wheel into an empty _vendor before running build_source.sh
with SLIM unset.

## Self-hosted alternative

## 1. Build the package

```
./build_source.sh
```

Produces `dist/index.yml` and `dist/partial_dup_checker.zip` with any dependencies supplied in `_vendor/`. Re-run
after any change and re-host - the version string includes a build stamp so Stash
sees it as an update.

## 2. Host the package

Serve only the contents of `dist/`. Stash must be able to download both files.

- For a local test, run `python3 -m http.server 8900 --bind 127.0.0.1` from `dist/` and use `http://127.0.0.1:8900/index.yml`. This works when Stash and the server share a network namespace.
- For Docker, mount `dist/` read-only in a static web server on the same private Docker network as Stash. Use the service name and internal port, for example `http://pdc-source:8080/index.yml`.

## 3. Add the source in Stash

Settings > Plugins > **Available Plugins** > **Add Source**:

- Name: `PartialDup`
- Source URL: the `index.yml` URL from step 2
- Local path: `partialdup` (any label)

Then find "Partial Duplicate Checker" under that source and click Install. Updates
appear there whenever you rebuild + re-host with a newer build stamp.

## Optional test menu

Run python build_preview.py partial_dup_checker.zip pdc_preview_016 on a
trusted release. Install that separate directory alongside the main plugin.
Provide an independent, filtered plugin index named pdc-preview-016.sqlite
in the worker's temporary directory. Never link it to the main database.
The sample registers /partial-duplicates-preview and its own menu entry.
