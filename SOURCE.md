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

Produces `dist/index.yml` and `dist/partial_dup_checker.zip` (the zip bundles the
plugin plus its `_vendor/` Python deps, so the install is self-contained). Re-run
after any change and re-host - the version string includes a build stamp so Stash
sees it as an update.

## 2. Host `dist/` somewhere Stash can reach

Stash sources are HTTP(S) URLs. Pick one:

- Quick test (same host): `cd dist && python3 -m http.server 89000` then add
  `http://<host>:8900/index.yml`.
- Durable, internal (recommended for the media-vm): run a tiny static file server
  on the same Docker network as Stash, no auth in front, e.g. add to
  `docker-compose.yml`:

  ```yaml
    pdc-source:
      image: halverneus/static-file-server:latest
      container_name: pdc-source
      restart: unless-stopped
      networks: [arr_net]
      volumes:
        - /opt/arr/pdc-source:/web:ro
      environment:
        - FOLDER=/web
  ```

  Copy `dist/*` into `/opt/arr/pdc-source/`, `docker compose up -d pdc-source`,
  then the source URL is `http://pdc-source:8080/index.yml` (reachable from Stash
  on `arr_net`; no Authelia in the way).

- Public: commit `dist/` to a GitHub repo and use the raw/Pages URL, or serve it
  behind Caddy on a path that bypasses Authelia (Stash must fetch it unauthenticated).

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
