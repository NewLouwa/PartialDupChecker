#!/usr/bin/env python3
"""PartialDupChecker — Stash plugin backend.

Detects PARTIAL video duplicates that Stash's built-in (whole-file phash)
duplicate finder misses, in three levels:

    DUPLICATE      same content end-to-end (re-encode / recrop / rewatermark)
    PART/CONTAINS  one video is a contiguous chunk of a longer one
    CUT/MONTAGE    partial, reordered, or spliced overlap (compilation)

It is a SEPARATE plugin that COMPLEMENTS the native tool — it never replaces it
and never mutates the library unless the user explicitly asks (opt-in `apply`).

Approach: build a per-scene perceptual-hash *timeline* (segment pHashes), index
the segments with LSH bands for candidate retrieval at scale, align candidate
pairs to localize matched time-ranges, and classify by coverage/contiguity/order.

--- Stash plugin contract (interface: raw) -------------------------------------
Stash invokes `python partialdup.py` and writes a JSON payload on stdin:

    {"args": {"action": "...", ...}, "server_connection": {...}}

We dispatch on args["action"] and print {"output": <result>, "error": <msg>} to
stdout, always exiting 0 so failures surface through runPluginOperation's
GraphQL error channel rather than crashing the Stash job. (Same contract the
MEGA Import plugin uses.)

Heavy deps (numpy, Pillow) are imported lazily inside the functions that need
them, so the module always loads — `check` and dispatch work even before those
deps are installed (e.g. on a fresh box, or when only running smoke tests).
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

# Vendor-aware import: if a bundled _vendor/ dir sits next to this file, add it as
# a FALLBACK (append, not prepend) so the system/installed packages always win and
# _vendor is used only when a dep is otherwise missing. This is essential because
# _vendor ships platform-specific binaries (numpy/Pillow musllinux wheels for the
# Alpine prod container) — prepending would shadow the local install and crash on
# a different platform (e.g. Windows). Appending lets the same folder work on both:
# local uses its installed numpy/Pillow; Alpine prod falls through to _vendor.
_VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
if os.path.isdir(_VENDOR) and _VENDOR not in sys.path:
    sys.path.append(_VENDOR)

VERSION = "0.21.4"
PLUGIN_ID = "partial_dup_checker"
LOG_PREFIX = "[partialdup]"

# Module-level server connection (scheme/port/session cookie), captured in main()
# so the detached worker can call back into Stash.
_SERVER_CONNECTION = None


# --------------------------------------------------------------------------- #
# Result encoding + logging
# --------------------------------------------------------------------------- #
def _log(msg):
    """Write a line to stderr (line-buffered) - shows up in Stash's plugin log."""
    print(f"{LOG_PREFIX} {msg}", file=sys.stderr, flush=True)


def _plog(level, msg):
    """Emit the Stash plugin-log protocol on stderr: SOH<level>STX<message>.
    When the plugin runs as a Stash Task this drives the Tasks log + progress bar
    (level 'p' = progress 0..1). Harmless when detached (goes to the worker log)."""
    try:
        sys.stderr.write("\x01%s\x02%s\n" % (level, msg))
        sys.stderr.flush()
    except Exception:
        pass


def _progress(frac):
    _plog("p", "%.4f" % max(0.0, min(1.0, float(frac))))


def _write(result, error):
    """Emit {"output": result, "error": error} and exit 0.

    Errors are encoded in the payload (not via a non-zero exit) so Stash routes
    them through runPluginOperation's GraphQL error instead of failing the job.
    """
    sys.stdout.write(json.dumps({"output": result, "error": error}))
    sys.stdout.flush()
    sys.exit(0)


class PdcError(Exception):
    """A handled, user-facing error (returned as {"error": ...})."""


# --------------------------------------------------------------------------- #
# GraphQL bridge to Stash  (copied pattern from MEGA Import _gql)
# --------------------------------------------------------------------------- #
def _gql(server_connection, query, variables=None):
    """POST a GraphQL query/mutation to the local Stash using the session cookie.

    Returns the parsed JSON ({"data": ..., "errors": ...}).
    """
    import requests

    sc = server_connection or {}
    scheme = (sc.get("Scheme") or "http").lower()
    port = sc.get("Port") or 9999
    url = f"{scheme}://localhost:{port}/graphql"
    cookies = {}
    sk = sc.get("SessionCookie") or {}
    if sk.get("Name"):
        cookies[sk["Name"]] = sk.get("Value", "")
    r = requests.post(
        url,
        json={"query": query, "variables": variables or {}},
        cookies=cookies,
        timeout=120,
    )
    return r.json()


def _gql_data(server_connection, query, variables=None):
    """_gql but raise PdcError on GraphQL errors and return the `data` dict."""
    resp = _gql(server_connection, query, variables)
    if not isinstance(resp, dict):
        raise PdcError(f"GraphQL: unexpected response: {resp!r}")
    if resp.get("errors"):
        msgs = "; ".join(e.get("message", str(e)) for e in resp["errors"])
        raise PdcError(f"GraphQL error: {msgs}")
    return resp.get("data") or {}


def _still_there(sc, kind, ids, fields="id"):
    """{id: item} for the scenes or images Stash still holds.

    Stash refuses a whole list when one of its IDs was deleted, so then each ID is asked by itself.
    """
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    many = "findScenes" if kind == "scene" else "findImages"
    try:
        data = _gql_data(sc, "query($ids:[Int!]){%s(%s_ids:$ids, filter:{per_page:-1}){%ss{%s}}}"
                         % (many, kind, kind, fields), {"ids": ids})
        return {int(x["id"]): x for x in data[many][kind + "s"]}
    except PdcError as ex:
        if "not found" not in str(ex):
            raise
    out = {}
    for n in range(0, len(ids), 100):
        data = _gql_data(sc, "{%s}" % " ".join(
            "i%d:%s(id:%d){%s}" % (i, "findScene" if kind == "scene" else "findImage", i, fields)
            for i in ids[n:n + 100]))
        out.update({int(x["id"]): x for x in data.values() if x})
    return out


def _forget_images(conn, ids):
    ids = list(ids)
    with conn:
        for n in range(0, len(ids), 400):
            part = ids[n:n + 400]
            q = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM image_groups WHERE image_a IN ({q}) OR image_b IN ({q})", part + part)


def _stash_base_url(server_connection):
    """Base http(s)://localhost:port for fetching generated assets (sprites/vtt)."""
    sc = server_connection or {}
    scheme = (sc.get("Scheme") or "http").lower()
    port = sc.get("Port") or 9999
    return f"{scheme}://localhost:{port}"


def _stash_cookies(server_connection):
    sc = server_connection or {}
    sk = sc.get("SessionCookie") or {}
    return {sk["Name"]: sk.get("Value", "")} if sk.get("Name") else {}


# --------------------------------------------------------------------------- #
# SQLite index / state
# --------------------------------------------------------------------------- #
_SCHEMA = """
CREATE TABLE IF NOT EXISTS ignored_media (
    scene_id INTEGER PRIMARY KEY, title TEXT, path TEXT, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ignored_pairs (
    lo INTEGER NOT NULL, hi INTEGER NOT NULL, PRIMARY KEY(lo,hi)
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, a INTEGER NOT NULL,
    b INTEGER, fields TEXT NOT NULL, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT
);
-- One row per fingerprinted scene.
CREATE TABLE IF NOT EXISTS scenes (
    scene_id    INTEGER PRIMARY KEY,
    file_hash   TEXT,        -- oshash/phash of primary file (skip re-index if unchanged)
    title       TEXT,
    path        TEXT,
    duration    REAL,
    n_segments  INTEGER,
    mode        TEXT,        -- 'fast' (sprite) | 'deep' (ffmpeg)
    indexed_at  REAL
);
-- Ordered pHash timeline: one row per sampled segment.
CREATE TABLE IF NOT EXISTS segments (
    scene_id    INTEGER,
    idx         INTEGER,     -- position in the scene's timeline
    t_seconds   REAL,        -- timestamp of the sample
    phash       INTEGER,     -- 64-bit DCT perceptual hash
    PRIMARY KEY (scene_id, idx)
);
-- LSH band index for candidate retrieval (split each 64-bit phash into bands).
CREATE TABLE IF NOT EXISTS hash_bands (
    band_no     INTEGER,
    band_val    INTEGER,
    scene_id    INTEGER,
    idx         INTEGER
);
CREATE INDEX IF NOT EXISTS idx_band ON hash_bands (band_no, band_val);
CREATE INDEX IF NOT EXISTS idx_band_scene ON hash_bands (scene_id);
-- Image near-duplicate pairs (d <= image_dup_hamming), for keep-one-flag-rest.
CREATE TABLE IF NOT EXISTS image_groups (
    image_a    INTEGER,
    image_b    INTEGER,
    distance   INTEGER,
    created_at REAL
);
CREATE INDEX IF NOT EXISTS idx_imgroups_a ON image_groups (image_a);
-- Detected relationships (one group = one match between two scenes).
CREATE TABLE IF NOT EXISTS groups (
    group_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    level       TEXT,        -- 'DUPLICATE' | 'PART' | 'CUT'
    scene_a     INTEGER,     -- longer / containing scene
    scene_b     INTEGER,     -- shorter / contained scene
    confidence  REAL,
    coverage_a  REAL,
    coverage_b  REAL,
    runs_json   TEXT,        -- matched time-ranges
    applied     INTEGER DEFAULT 0,
    created_at  REAL
);
"""

# Tunable detection config; persisted in meta and overridable via set_config.
DEFAULT_CONFIG = {
    "mode": "hybrid",            # 'fast' | 'deep' | 'hybrid'
    "deep_interval_s": 2.0,      # ffmpeg deep-pass sampling cadence (seconds)
    "segment_hamming": 7,        # max per-segment Hamming distance for a match (stricter = fewer coincidences)
    "band_count": 4,             # LSH bands (64 bits / 4 = 16-bit bands)
    "min_candidate_segs": 4,     # scene pair shortlisted if it shares >= this many segments
    "min_run_segs": 2,           # ignore matched runs shorter than this (noise)
    "gap_tol": 1,                # tolerate this many missing seeds inside a run
    "max_bucket": 200,           # skip non-discriminative band buckets (blank/common frames)
    "top_k_candidates": 30,      # per-scene fanout cap (bounds the candidate set at scale)
    "max_candidate_pairs": 200000,  # hard cap on total candidate pairs (logged if hit)
    "max_deep_scenes": 300,      # hybrid: max distinct scenes to deep-fingerprint (ffmpeg budget)
    "max_deep_pairs": 3000,      # hybrid: max cross-space pairs to deep-confirm
    "max_deep_seconds": 900,     # hybrid: wall-clock cap on deep-confirm (guarantees the scan finishes)
    "dup_min_coverage": 0.95,    # DUPLICATE: coverage both ways
    "part_min_coverage": 0.90,   # PART: longest contiguous run as a fraction of the shorter
    "cut_min_coverage": 0.60,    # CUT/MONTAGE: total coverage of the shorter clip
    "min_match_seconds": 6.0,    # reject matches whose longest shared run is shorter than this
                                 # (unless the clip is near-fully covered) — kills scattered
                                 # coincidental frame matches between similar-looking videos
    "ffmpeg_path": "",           # override; else PDC_FFMPEG env / PATH
    "ffprobe_path": "",          # override; else PDC_FFPROBE env / PATH
    "ffmpeg_timeout_s": 600,     # minimum timeout per decode
    # --- images (use Stash's native per-image phash) ---
    "image_dup_hamming": 4,      # d <= this  -> duplicate (keep one, flag rest)
    "image_neighbour_hamming": 10,  # dup < d <= this -> "similar" -> gallery cluster
    "image_min_cluster": 3,      # similar clusters smaller than this are ignored
    "image_max_bucket": 800,     # skip non-discriminative phash band buckets
    "gallery_prefix": "Similar images",  # gallery title prefix
    "gallery_skip_in_gallery": True,     # default: ignore images already in ANY gallery (only
                                         # cluster un-galleried images). Set False to cluster
                                         # across galleries (uses gallery_exclude_ids below).
    "gallery_exclude_ids": [],           # gallery ids whose images are excluded from the scan
                                         # entirely (dup + similar) - "skip this gallery"
    "gallery_dry_run": True,     # report planned galleries WITHOUT creating them (safety default)
    "gallery_max_create": 200,   # cap galleries created per run
}


def _db_path():
    if PLUGIN_ID == 'pdc_preview_016':
        return os.path.join(tempfile.gettempdir(), 'pdc-preview-016.sqlite')
    return os.environ.get("PDC_DB") or os.path.join(
        tempfile.gettempdir(), ".partialdup.sqlite"
    )


def _connect():
    conn = sqlite3.connect(_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    # WAL + busy_timeout: the detached worker writes for the whole scan while the
    # request process reads/writes status & results on its own connection. WAL lets
    # readers proceed during writes; busy_timeout makes every connection wait out a
    # lock instead of immediately raising "database is locked".
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.Error:
        pass
    conn.executescript(_SCHEMA)
    return conn


def _meta_get(conn, key, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["v"])
    except (json.JSONDecodeError, TypeError):
        return row["v"]


def _meta_set(conn, key, value):
    conn.execute(
        "INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)",
        (key, json.dumps(value)),
    )
    conn.commit()


# Keys managed on Stash's native Settings > Plugins page (see the `settings:`
# block in partial_dup_checker.yml). A value set there wins over the same key
# saved via set_config; unset native keys fall through to the saved/default.
_NATIVE_KEYS = ("ffmpeg_path", "ffprobe_path", "ffmpeg_timeout_s",
                "image_dup_hamming", "image_neighbour_hamming",
                "image_min_cluster", "gallery_prefix", "gallery_max_create")


def _native_settings():
    """Read this plugin's settings from Stash (Settings > Plugins page).

    Returns only the keys the user actually set there, coerced to the type of
    the corresponding DEFAULT_CONFIG value. Unreachable Stash / no server
    connection (e.g. unit tests) -> {}.
    """
    if not _SERVER_CONNECTION:
        return {}
    try:
        data = _gql_data(_SERVER_CONNECTION, "query { configuration { plugins } }")
        raw = ((data.get("configuration") or {}).get("plugins") or {}).get(PLUGIN_ID) or {}
    except Exception:
        return {}
    out = {}
    for k in _NATIVE_KEYS:
        v = raw.get(k)
        if v is None or v == "":
            continue
        d = DEFAULT_CONFIG[k]
        try:
            if isinstance(d, bool):
                v = bool(v)
            elif isinstance(d, int):
                v = int(v)
            elif isinstance(d, float):
                v = float(v)
            else:
                v = str(v)
        except (TypeError, ValueError):
            continue
        out[k] = v
    return out


def _get_config(conn):
    """DEFAULT_CONFIG <- saved overrides (set_config) <- native plugin settings."""
    cfg = dict(DEFAULT_CONFIG)
    saved = _meta_get(conn, "config", {})
    if isinstance(saved, dict):
        cfg.update(saved)
    cfg.update(_native_settings())
    # UI preferences must never invalidate a paused confirmation checkpoint.
    cfg.pop("temporary_trash", None)
    cfg.pop("acceleration", None)
    cfg.pop("remote_access", None)
    return cfg


# --------------------------------------------------------------------------- #
# Detached worker (survives UI/tab close)  — pattern from MEGA Import
# --------------------------------------------------------------------------- #
def _pid_alive(pid):
    if not pid:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            k = ctypes.windll.kernel32
            # A Win64 HANDLE is 64-bit; without explicit restype/argtypes ctypes
            # marshals it through a 32-bit int and can corrupt the handle (wrong
            # liveness, leaked handle). Pin the signatures.
            k.OpenProcess.restype = wintypes.HANDLE
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.GetExitCodeProcess.restype = wintypes.BOOL
            k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                code = wintypes.DWORD()
                ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            finally:
                k.CloseHandle(h)
            if not ok:
                return True  # query failed → assume alive (avoid spawning a 2nd worker)
            return code.value == 259  # STILL_ACTIVE
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _spawn_worker(server_connection, kind="video"):
    """Spawn a detached background process running the scan pipeline.

    Stash kills request-bound plugin subprocesses on client disconnect, so the
    long-running scan must run in a process detached from the request. `kind`
    selects the video scan or the image scan.
    """
    import subprocess

    payload = json.dumps(
        {"action": "__worker", "kind": kind, "server_connection": server_connection or {}}
    ).encode("utf-8")
    logf = open(_db_path() + ".worker.log", "ab")
    kwargs = {
        "stdin": subprocess.PIPE,
        "stdout": logf,
        "stderr": logf,
        "close_fds": True,
    }
    if sys.platform.startswith("win"):
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        kwargs["creationflags"] = 0x00000008 | 0x00000200
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen([sys.executable, os.path.abspath(__file__)], **kwargs)
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
    except Exception:
        pass
    return proc.pid


# --------------------------------------------------------------------------- #
# Scan status helpers
# --------------------------------------------------------------------------- #
def _set_status(conn, **fields):
    if fields.get("phase") in {"enumerating", "img-enumerate", "starting", "img-starting", "reset"}:
        scope = "images" if fields["phase"].startswith("img-") else "video"
        st = {"started_at": time.time(), "scope": scope, "errors": 0}
    else:
        st = _meta_get(conn, "scan_status", {}) or {}
    st.update(fields)
    st["updated_at"] = time.time()
    _meta_set(conn, "scan_status", st)
    _pause_point(conn, st)
    return st


def _set_image_status(conn, **fields):
    """The image scan keeps its own status: a video scan can run or stay paused
    for days, and must neither hide the image results nor hold back a new scan."""
    st = {} if fields.get("phase") == "img-starting" else _meta_get(conn, "image_status", {}) or {}
    st.setdefault("started_at", time.time())
    st.update(fields, scope="images", updated_at=time.time())
    _meta_set(conn, "image_status", st)
    return st


def _image_status(conn):
    st = _meta_get(conn, "image_status", {}) or {}
    pid = st.get("worker_pid")
    st["worker_alive"] = _pid_alive(pid)
    if st.get("running") and not st["worker_alive"] and (
            pid or time.time() - st.get("started_at", 0) > 30):
        st.update(running=False, phase="interrupted")
    return st


def _image_busy():
    conn = _connect()
    try:
        return bool(_occupied(_image_status(conn)))
    finally:
        conn.close()


def _ffmpeg_paths(cfg=None):
    """Locate ffmpeg/ffprobe: config override → env override → PATH."""
    cfg = cfg or {}
    ffmpeg = (cfg.get("ffmpeg_path") or os.environ.get("PDC_FFMPEG")
              or shutil.which("ffmpeg"))
    ffprobe = (cfg.get("ffprobe_path") or os.environ.get("PDC_FFPROBE")
               or shutil.which("ffprobe"))
    return ffmpeg, ffprobe


def _dep_available(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Perceptual hashing (64-bit DCT pHash) + LSH bands
# --------------------------------------------------------------------------- #
_MASK64 = (1 << 64) - 1
_DCT32 = None  # cached 32x32 DCT-II basis matrix (numpy)


def _dct_matrix(n):
    """DCT-II basis matrix D[k,i] = cos(pi*(2i+1)*k / 2n). 2-D DCT = D @ img @ D.T.

    The per-axis scale factors are omitted: pHash thresholds each coefficient
    against the *median*, so any global scaling leaves the resulting bits
    unchanged. This matches imagehash's phash bits without needing scipy.
    """
    import numpy as np

    i = np.arange(n)
    k = i.reshape(-1, 1)
    return np.cos(np.pi * (2 * i + 1) * k / (2 * n)).astype("float64")


def _phash_from_gray32(arr):
    """pHash a 32x32 grayscale float array → unsigned 64-bit int."""
    import numpy as np

    global _DCT32
    if _DCT32 is None:
        _DCT32 = _dct_matrix(32)
    d = _DCT32 @ arr.astype("float64") @ _DCT32.T
    low = d[:8, :8]
    med = np.median(low)
    bits = (low > med).flatten()
    h = 0
    for b in bits:
        h = (h << 1) | int(b)
    return h


def _phash_pil(img):
    """pHash a PIL image (any size/mode) → unsigned 64-bit int."""
    import numpy as np

    g = img.convert("L").resize((32, 32))
    return _phash_from_gray32(np.asarray(g, dtype="float64"))


def _hamming(a, b):
    """Hamming distance between two unsigned ints (0..64 for pHashes)."""
    return (a ^ b).bit_count()


def _bands(phash, band_count):
    """Split a 64-bit hash into band_count equal sub-words (LSH buckets)."""
    width = 64 // band_count
    mask = (1 << width) - 1
    return [(phash >> (b * width)) & mask for b in range(band_count)]


def _u2s(u):
    """Map an unsigned 64-bit int to signed for SQLite storage (it rejects >=2^63)."""
    return u - (1 << 64) if u >= (1 << 63) else u


def _s2u(s):
    return s & _MASK64


# --------------------------------------------------------------------------- #
# Fingerprint extraction: sprite fast-pass + ffmpeg deep-pass
# --------------------------------------------------------------------------- #
def _vtt_ts(s):
    """Parse a WebVTT timestamp 'HH:MM:SS.mmm' or 'MM:SS.mmm' → seconds."""
    s = s.strip()
    parts = s.split(":")
    try:
        if len(parts) == 3:
            h, m, sec = parts
            return int(h) * 3600 + int(m) * 60 + float(sec)
        if len(parts) == 2:
            m, sec = parts
            return int(m) * 60 + float(sec)
        return float(s)
    except ValueError:
        return 0.0


def _parse_vtt(text):
    """Parse a Stash sprite VTT → ordered list of (t_start_seconds, (x, y, w, h))."""
    import re

    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().splitlines()
        t_line = xywh = None
        for ln in lines:
            if "-->" in ln:
                t_line = ln
            m = re.search(r"#xywh=(\d+),(\d+),(\d+),(\d+)", ln)
            if m:
                xywh = tuple(int(x) for x in m.groups())
        if t_line and xywh:
            start = t_line.split("-->")[0].strip()
            out.append((_vtt_ts(start), xywh))
    out.sort(key=lambda r: r[0])
    return out


def _http_get(url, server_connection, *, binary=False, timeout=60):
    import requests

    r = requests.get(url, cookies=_stash_cookies(server_connection), timeout=timeout)
    r.raise_for_status()
    return r.content if binary else r.text


def _sprite_timeline(scene, server_connection):
    """Fast pass: fetch the scene's sprite sheet + VTT, crop each cell, pHash it.

    Returns an ordered [(t_seconds, phash)] timeline (≈30 s spacing — coarse, good
    for whole-video DUPLICATE and rough PART; short cuts need the deep pass).
    """
    from io import BytesIO
    from PIL import Image

    if not scene.get("sprite_url") or not scene.get("vtt_url"):
        raise PdcError("scene has no sprite/vtt (not generated)")
    cues = _parse_vtt(_http_get(scene["vtt_url"], server_connection))
    if not cues:
        raise PdcError("empty/unparseable VTT")
    sheet = Image.open(BytesIO(_http_get(scene["sprite_url"], server_connection, binary=True)))
    sheet.load()
    timeline = []
    for t, (x, y, w, h) in cues:
        cell = sheet.crop((x, y, x + w, y + h))
        timeline.append((t, _phash_pil(cell)))
    return timeline


def _remote_access(conn):
    value = (_meta_get(conn, "config", {}) or {}).get("remote_access")
    return "transfer" if value == "transfer" else "shared"


def _acceleration(conn):
    value = (_meta_get(conn, "config", {}) or {}).get("acceleration", "auto")
    return value if value in ("auto", "cpu", "off", "remote", "remote-hevc") else "cpu"


def _resources():
    """Conservative Linux host and cgroup v2 budget. Unknown capacity never enables parallelism."""
    from pathlib import Path
    def read(name):
        return Path(name).read_text().strip()
    def pressure(kind):
        return float(read("/proc/pressure/"+kind).split("avg10=")[1].split()[0])
    try:
        cores = len(os.sched_getaffinity(0))
        mem = int(read("/proc/meminfo").split("MemAvailable:")[1].split()[0])*1024
        root = Path("/sys/fs/cgroup")
        if not (root/"cgroup.controllers").exists():
            return None
        rel = next(x[3:] for x in read("/proc/self/cgroup").splitlines() if x.startswith("0::"))
        group = (root/rel.lstrip("/")).resolve()
        if not group.is_relative_to(root) or not group.is_dir():
            return None
        while True:
            if (group/"cpu.max").exists():
                limit, period = read(group/"cpu.max").split()
                if limit!="max":
                    cores=min(cores,max(1,int(limit)//int(period)))
            if (group/"memory.max").exists():
                limit=read(group/"memory.max")
                if limit!="max":
                    mem=min(mem,int(limit)-int(read(group/"memory.current")))
            if group==root:
                break
            group=group.parent
        return cores, mem, os.getloadavg()[0], pressure("cpu"), pressure("memory"), pressure("io")
    except (AttributeError, OSError, StopIteration, IndexError, ValueError, ZeroDivisionError):
        return None


def _budget(metrics):
    # Threads per decoder, maximum simultaneous decoders. Leave capacity for Stash.
    if not metrics:
        return 2,1
    cores,mem,load,cpu,ram,io=metrics
    if cores<=2 or mem<1024**3 or ram>=1 or io>=10:
        return 1,1
    if cpu>=10 or load>=cores*.7:
        return 2,1
    if cores>=6 and mem>=3*1024**3 and load<=cores*.45 and cpu<3 and ram<.2 and io<2:
        return 2,2
    return min(4,max(1,cores//2)),1


def _gpu_devices():
    import glob
    if os.access("/dev/nvidiactl",os.R_OK|os.W_OK) and glob.glob("/dev/nvidia[0-9]*"):
        yield ("cuda","0")
    for node in sorted(glob.glob("/dev/dri/renderD*")):
        if os.access(node,os.R_OK|os.W_OK):
            yield ("vaapi",node)


_GPU_METHODS={}
def _gpu(ffmpeg):
    import subprocess
    devices=list(_gpu_devices())
    if not devices:
        return None
    if ffmpeg not in _GPU_METHODS:
        try:
            result=subprocess.run([ffmpeg,"-hide_banner","-hwaccels"],
                                  capture_output=True,text=True,timeout=4,check=True)
            _GPU_METHODS[ffmpeg]=set(result.stdout.split())
        except (OSError,ValueError,subprocess.SubprocessError):
            _GPU_METHODS[ffmpeg]=set()
    return next((d for d in devices if d[0] in _GPU_METHODS[ffmpeg]),None)


def _adaptive_run(cmd, timeout, report):
    import subprocess
    mode=getattr(report,"acceleration","off")
    if mode=="off":
        return _run_decoder(cmd,timeout,report)
    if mode=="remote-service":
        # Explicit CUDA frames: no hidden software fallback. Restrict demuxing to local media.
        hw=[cmd[0],"-nostdin","-protocol_whitelist","file","-format_whitelist",
            "mov,matroska,webm,avi,mpegts,mpeg,asf,flv","-hwaccel","cuda",
            "-hwaccel_output_format","cuda","-threads","1","-filter_threads","1",*cmd[1:-1],
            "-threads","1",cmd[-1]]
        i=hw.index("-vf")+1
        # Drop unsampled frames on device, before transfer. Use the same software scale and DCT.
        hw[i]=hw[i].replace("scale=32:32","hwdownload,format=nv12,format=yuv420p,scale=32:32")
        report.backend="cuda"
        return _run_decoder(hw,timeout,report)
    threads,_=_budget(_resources())
    if getattr(report,"parallel",False):
        threads=min(threads,2)
    report.threads=threads
    report.backend="cpu-fallback" if mode=="remote" else "cpu"
    cmd=[cmd[0],"-threads",str(threads),"-filter_threads","1",*cmd[1:-1],
         "-threads","1",cmd[-1]]
    device=_gpu(cmd[0]) if mode=="auto" and not getattr(report,"parallel",False) else None
    if device:
        api,node=device
        hw=[cmd[0],"-hwaccel",api,"-hwaccel_device",node,"-hwaccel_output_format",api,*cmd[1:]]
        i=hw.index("-vf")+1
        # Require actual hardware frames. Unsupported formats fall back rather than
        # silently reporting a software decode as GPU accelerated.
        hw[i]="hwdownload,format=nv12,"+hw[i]
        report.backend=api
        start=time.perf_counter()
        try:
            result=_run_decoder(hw,timeout,report)
            if result.returncode==0 and len(result.stdout)>=1024:
                return result
        except (OSError,subprocess.TimeoutExpired):
            pass
        timeout-=time.perf_counter()-start
        if timeout<=0:
            raise subprocess.TimeoutExpired(cmd,0)
        report.backend="cpu-fallback"
    return _run_decoder(cmd,timeout,report)


def _decode_progress(conn, sid, duration):
    """Report FFmpeg output position independently of cooperative pause points."""
    started=time.perf_counter()
    def report(position):
        elapsed=time.perf_counter()-started
        _meta_set(conn, "decode_progress", None if position is None else {
            "scene_id": sid, "seconds": position, "duration": duration,
            "speed":round(position/elapsed,1) if position and elapsed>=1 else None,
            "backend":getattr(report,"backend","default"),"threads":getattr(report,"threads",0),
            "parallel":getattr(report,"parallel",False),
            "pid": os.getpid(), "updated_at": time.time()})
    report.acceleration = _acceleration(conn)
    report.remote_access = _remote_access(conn)
    if report.acceleration=="remote-hevc":
        report.probe=_ffmpeg_paths(_meta_get(conn,"config",{}) or {})[1]
    report.duration = duration
    return report


def _run_decoder(cmd, timeout, report):
    import subprocess
    if report is None:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    with tempfile.TemporaryDirectory(prefix="pdc-progress-") as folder:
        path = os.path.join(folder, "progress")
        cmd = [cmd[0], "-nostats", "-progress", path, *cmd[1:]]
        deadline = time.monotonic() + timeout
        report(0)
        try:
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    offset = 0
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(cmd, timeout)
                        try:
                            out, err = proc.communicate(timeout=min(1.0, remaining))
                            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
                        except subprocess.TimeoutExpired:
                            if os.path.isfile(path):
                                with open(path, "rb") as progress:
                                    progress.seek(offset)
                                    rows = progress.read().split(b"\n")
                                offset += sum(len(line)+1 for line in rows[:-1])
                                for line in reversed(rows[:-1]):
                                    k, _, v = line.strip().partition(b"=")
                                    if k == b"out_time_us" and v.isdigit():
                                        report(int(v)/1000000)
                                        break
                except BaseException:
                    proc.kill()
                    proc.communicate()
                    raise
        finally:
            report(None)


def _decode_timeout(cfg, duration):
    # At least the configured allowance; allow 1 s per 4 s of footage plus startup.
    import math
    base = max(1, int(cfg.get("ffmpeg_timeout_s") or 600))
    return max(base, min(7200, 30 + math.ceil(max(0, duration or 0) / 4)))


def _ffmpeg_timeline(path, interval_s, ffmpeg, timeout=600, report=None):
    """Deep pass: sample 1 frame / interval_s, scaled to 32x32 gray, via a raw
    pipe (raw frames stay in memory) → ordered [(t_seconds, phash)] timeline.

    A hard timeout bounds a single decode: a malformed/huge file could otherwise
    make ffmpeg hang and freeze the whole scan. On timeout the scene is skipped.
    """
    import subprocess

    import numpy as np

    if not ffmpeg:
        raise PdcError("ffmpeg not found (set ffmpeg_path or PDC_FFMPEG)")
    if not path or not os.path.exists(path):
        raise PdcError(f"file not found: {path}")
    interval_s = max(0.2, float(interval_s))
    if getattr(report,"acceleration",None) in ("remote","remote-hevc"):
        import pdc_remote
        if report.acceleration=="remote-hevc":
            probe=getattr(report,"probe",None) or os.environ.get("PDC_FFPROBE") or shutil.which("ffprobe")
            report.acceleration="remote" if pdc_remote.hevc(path,probe) else "cpu"
    if getattr(report,"acceleration",None)=="remote":
        started=time.perf_counter()
        frames=pdc_remote.attempt(path,interval_s,report.duration,timeout,report)
        if frames is not None:
            return frames
        timeout-=time.perf_counter()-started
        if timeout<=0:
            raise PdcError("Remote decode timed out")
    cmd = [
        ffmpeg, "-v", "error", "-i", path,
        "-vf", f"fps=1/{interval_s},scale=32:32,format=gray",
        "-f", "rawvideo", "pipe:1",
    ]
    # For sub-interval clips ask for the first real frame. Keep the existing
    # timeline cadence and rounding for normal clips and old cached hashes.
    duration = getattr(report, "duration", None)
    if isinstance(duration,(int,float)) and 0 < duration < interval_s:
        cmd[cmd.index("-vf")+1] = "scale=32:32,format=gray"
        cmd[-1:-1] = ["-frames:v","1"]
    elif not duration:
        cmd[cmd.index("-vf")+1] = f"fps=1/{interval_s}:round=up,scale=32:32,format=gray"
    try:
        proc = _adaptive_run(cmd, timeout, report)
    except subprocess.TimeoutExpired:
        raise PdcError(f"ffmpeg timed out after {timeout}s: {path}")
    if proc.returncode != 0:
        raise PdcError(f"ffmpeg failed: {proc.stderr.decode('utf-8', 'replace')[:200]}")
    data = proc.stdout
    frame = 32 * 32
    timeline = []
    for idx in range(len(data) // frame):
        chunk = data[idx * frame:(idx + 1) * frame]
        arr = np.frombuffer(chunk, dtype=np.uint8).reshape(32, 32)
        timeline.append((idx * interval_s, _phash_from_gray32(arr)))
    return timeline


def _file_hash(scene):
    return (scene.get("oshash") or scene.get("phash")
            or f"{scene.get('path')}:{scene.get('duration')}")


def _index_scene(conn, scene, pass_kind, cfg, server_connection, ffmpeg):
    """Fingerprint one scene and (re)write its segment + band rows.

    pass_kind: 'fast' (sprite) or 'deep' (ffmpeg). Returns segment count.
    Skips work if the file hash + pass already match what's indexed.
    """
    sid = scene["id"]
    # Index signature = file identity + pass + (for deep) the sampling interval.
    # The interval MUST be part of it: the diagonal alignment assumes a uniform
    # cadence, so two scenes indexed at different intervals can't be matched.
    # Re-index whenever any of these change.
    fh = _file_hash(scene)
    sig = f"{fh}|deep|{cfg['deep_interval_s']}" if pass_kind == "deep" else f"{fh}|fast"
    row = conn.execute(
        "SELECT file_hash, n_segments, mode FROM scenes WHERE scene_id=?", (sid,)
    ).fetchone()
    if row and row["file_hash"] == sig and (row["n_segments"] or 0) > 0 \
            and row["mode"] == pass_kind:
        return row["n_segments"]

    if pass_kind == "deep":
        timeline = _ffmpeg_timeline(scene["path"], cfg["deep_interval_s"], ffmpeg,
                                    _decode_timeout(cfg, scene.get("duration")),
                                    _decode_progress(conn, sid, scene.get("duration")))
    else:
        timeline = _sprite_timeline(scene, server_connection)

    band_count = cfg["band_count"]
    seg_rows, band_rows = [], []
    for idx, (t, h) in enumerate(timeline):
        seg_rows.append((sid, idx, t, _u2s(h)))
        for b, bv in enumerate(_bands(h, band_count)):
            band_rows.append((b, _u2s(bv), sid, idx))  # signed: bands may be 64-bit wide

    # Atomic: DELETE both child tables + re-INSERT + upsert the scenes row all
    # commit together (or roll back together on failure) so a mid-write error
    # can't leave a stale n_segments with truncated segment/band rows.
    with conn:
        conn.execute("DELETE FROM segments WHERE scene_id=?", (sid,))
        conn.execute("DELETE FROM hash_bands WHERE scene_id=?", (sid,))
        conn.executemany("INSERT OR REPLACE INTO segments VALUES (?,?,?,?)", seg_rows)
        conn.executemany("INSERT INTO hash_bands VALUES (?,?,?,?)", band_rows)
        conn.execute(
            "INSERT OR REPLACE INTO scenes "
            "(scene_id, file_hash, title, path, duration, n_segments, mode, indexed_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (sid, sig, scene["title"], scene["path"], scene["duration"],
             len(timeline), pass_kind, time.time()),
        )
    return len(timeline)


# --------------------------------------------------------------------------- #
# Matching: candidate retrieval → alignment → 3-level classification
# --------------------------------------------------------------------------- #
def _candidate_pairs(seg_by_scene, cfg, progress=None):
    """Count distinct lower-scene segment hits without storing all scene pairs.

    Keep only bounded buckets and K best partners per scene. A bucket that
    overflows can never become eligible again. Rank breaks equal-score ties
    in first-shared-bucket order, then by scene ID.
    """
    import heapq
    from collections import Counter, defaultdict

    bands, limit = cfg["band_count"], cfg["max_bucket"]
    buckets = {}
    total = len(seg_by_scene)
    for i, (sid, rows) in enumerate(seg_by_scene.items()):
        if progress and i % 250 == 0:
            progress(i, 2 * total)
        for _, _, h in rows:
            for key in enumerate(_bands(h, bands)):
                entry = buckets.get(key)
                if entry is None:
                    buckets[key] = (len(buckets), [sid])
                elif len(entry[1]) <= limit:
                    entry[1].append(sid)
    slim = {key: (rank, tuple(dict.fromkeys(ids)))
            for key, (rank, ids) in buckets.items() if 1 < len(ids) <= limit}
    del buckets

    top = defaultdict(list)
    k = cfg["top_k_candidates"]
    if k <= 0:
        return []
    for i, (sid, rows) in enumerate(seg_by_scene.items()):
        if progress and i % 250 == 0:
            progress(total + i, 2 * total)
        score, first = Counter(), {}
        for _, _, h in rows:
            found = set()
            for key in enumerate(_bands(h, bands)):
                entry = slim.get(key)
                if not entry:
                    continue
                rank, peers = entry
                for other in peers:
                    if other > sid:
                        found.add(other)
                        if rank < first.get(other, 1 << 62):
                            first[other] = rank
            score.update(found)
        for other, n in score.items():
            if n < cfg["min_candidate_segs"]:
                continue
            item = (n, -first[other], -sid, -other)
            for x in (sid, other):
                heap = top[x]
                if len(heap) < k:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)
    if progress:
        progress(2 * total, 2 * total)
    ranked = {(-n, -a, -b) for heap in top.values() for n, _, a, b in heap}
    return [(a, b) for _, a, b in sorted(ranked)[:cfg["max_candidate_pairs"]]]


def _align_hashes(A, B, cfg):
    """Diagonal seed-and-extend alignment of two ordered pHash sequences.

    A contiguous copy shows up as a run of seed matches along a constant
    diagonal (i - j == offset); reordered/spliced montage pieces appear as
    separate runs on different diagonals. Returns (runs, avg_hamming) where each
    run = {a0, a1, b0, b1, segs} (inclusive segment-index ranges into A and B).
    """
    from collections import defaultdict

    max_h = cfg["segment_hamming"]
    band_count = cfg["band_count"]
    gap_tol = cfg["gap_tol"]

    # Seed via B's band buckets, then verify with direct Hamming.
    bbuckets = defaultdict(list)
    for j, h in enumerate(B):
        for b, bv in enumerate(_bands(h, band_count)):
            bbuckets[(b, bv)].append(j)

    seeds = []
    ham_sum = 0
    for i, h in enumerate(A):
        seen_j = set()
        for b, bv in enumerate(_bands(h, band_count)):
            for j in bbuckets.get((b, bv), ()):
                if j in seen_j:
                    continue
                seen_j.add(j)
                d = _hamming(h, B[j])
                if d <= max_h:
                    seeds.append((i, j, d))
    if not seeds:
        return [], 0.0

    # Group seeds by diagonal, then split each diagonal into runs at gaps.
    by_diag = defaultdict(list)
    for i, j, d in seeds:
        by_diag[i - j].append((i, j, d))
    runs = []
    for pts in by_diag.values():
        pts.sort()
        s = 0
        for k in range(1, len(pts) + 1):
            if k == len(pts) or pts[k][0] - pts[k - 1][0] > gap_tol + 1:
                seg = pts[s:k]
                ham = [p[2] for p in seg]
                runs.append({
                    "a0": seg[0][0], "a1": seg[-1][0],
                    "b0": seg[0][1], "b1": seg[-1][1],
                    "segs": len(seg),
                    "avg_h": sum(ham) / len(ham),
                })
                ham_sum += sum(ham)
                s = k
    total_seeds = sum(r["segs"] for r in runs)
    avg_hamming = ham_sum / total_seeds if total_seeds else 0.0
    return runs, avg_hamming


def _select_runs(runs, min_run):
    """Greedy non-overlapping decomposition: longest (lowest-Hamming) runs first,
    each claiming a B-segment interval no later run may reuse.

    Repetitive/near-static content spawns many overlapping seed runs; attributing
    each B segment to a single best run yields a clean, minimal set of matched
    regions (and a meaningful run count) instead of dozens of overlapping ones.
    """
    sig = sorted((r for r in runs if r["segs"] >= min_run),
                 key=lambda r: (-(r["b1"] - r["b0"] + 1), r["avg_h"]))
    claimed, selected = [], []
    for r in sig:
        b0, b1 = r["b0"], r["b1"]
        if any(not (b1 < c0 or b0 > c1) for c0, c1 in claimed):
            continue  # B interval overlaps an already-claimed match
        claimed.append((b0, b1))
        selected.append(r)
    selected.sort(key=lambda r: r["b0"])
    return selected


def _metrics(runs, len_a, len_b, cfg):
    """Coverage / contiguity / ordering metrics from a clean run decomposition."""
    # Clamp the min-run filter so a very short scene (e.g. a single-segment
    # timeline) is still analyzable instead of having its only run discarded.
    min_run = max(1, min(cfg["min_run_segs"], len_b))
    sel = _select_runs(runs, min_run)
    covered_a, cb_segs = set(), 0
    for r in sel:
        covered_a.update(range(r["a0"], r["a1"] + 1))
        cb_segs += r["b1"] - r["b0"] + 1  # selected runs are non-overlapping in B
    longest_b = max((r["b1"] - r["b0"] + 1 for r in sel), default=0)
    order_ok, prev = True, None  # runs sorted by b0; A starts should be monotonic
    for r in sel:
        if prev is not None and r["a0"] < prev:
            order_ok = False
            break
        prev = r["a0"]
    return {
        "coverage_a": len(covered_a) / len_a if len_a else 0.0,
        "coverage_b": min(1.0, cb_segs / len_b) if len_b else 0.0,
        "frac_longest_b": longest_b / len_b if len_b else 0.0,
        "n_sig_runs": len(sel),
        "order_preserved": order_ok,
        "sig_runs": sel,
    }


def _classify(m, cfg):
    """Map metrics → (level, confidence). A is the longer/containing scene."""
    cb, ca = m["coverage_b"], m["coverage_a"]
    if cb >= cfg["dup_min_coverage"] and ca >= cfg["dup_min_coverage"]:
        return "DUPLICATE", round(min(ca, cb), 3)
    if m["frac_longest_b"] >= cfg["part_min_coverage"]:
        # The shorter scene is (almost) one contiguous chunk of the longer one.
        return "PART", round(m["frac_longest_b"], 3)
    if cb >= cfg["cut_min_coverage"] and m["n_sig_runs"] >= 1:
        # Partial / reordered / spliced overlap — a cut or montage.
        return "CUT", round(cb, 3)
    return None, 0.0


def _match_pair(segs_x, segs_y, cfg):
    """Align two scenes' segment timelines and classify. Returns a dict or None.

    Picks the longer timeline as A (the containing scene).
    """
    if len(segs_x) >= len(segs_y):
        a_segs, b_segs, swap = segs_x, segs_y, False
    else:
        a_segs, b_segs, swap = segs_y, segs_x, True
    A = [h for _i, _t, h in a_segs]
    B = [h for _i, _t, h in b_segs]
    runs, avg_h = _align_hashes(A, B, cfg)
    if not runs:
        return None
    m = _metrics(runs, len(A), len(B), cfg)
    level, conf = _classify(m, cfg)
    if not level:
        return None
    # Attach time-ranges (a_* on the longer scene, b_* on the shorter).
    ta = [t for _i, t, _h in a_segs]
    tb = [t for _i, t, _h in b_segs]
    ranges = [{
        "a_start": round(ta[r["a0"]], 2), "a_end": round(ta[r["a1"]], 2),
        "b_start": round(tb[r["b0"]], 2), "b_end": round(tb[r["b1"]], 2),
        "segs": r["segs"],
    } for r in m["sig_runs"]]
    ranges.sort(key=lambda r: r["b_start"])
    # Evidence gate: a real cut/part shares a meaningful CONTIGUOUS span. Scattered
    # short coincidental matches (similar-looking but different videos) are rejected
    # unless the shorter clip is near-fully covered (a genuine tiny clip).
    longest_sec = max((r["b_end"] - r["b_start"] for r in ranges), default=0.0)
    if longest_sec < cfg["min_match_seconds"] and m["coverage_b"] < cfg["part_min_coverage"]:
        return None
    return {
        "level": level, "confidence": conf,
        "coverage_a": round(m["coverage_a"], 3),
        "coverage_b": round(m["coverage_b"], 3),
        "avg_hamming": round(avg_h, 2),
        "ranges": ranges, "swap": swap,
    }


def _load_segments(conn, active=None):
    """Load all indexed segments grouped by scene → {sid: [(idx, t, unsigned_hash)]}."""
    seg_by_scene = {}
    rows = conn.execute(
        "SELECT scene_id, idx, t_seconds, phash FROM segments ORDER BY scene_id, idx"
    )
    for r in rows:
        if active is not None and r["scene_id"] not in active:
            continue
        seg_by_scene.setdefault(r["scene_id"], []).append(
            (r["idx"], r["t_seconds"], _s2u(r["phash"]))
        )
    return seg_by_scene


class DecodeEstimate:
    """Weight uncached unique scenes by runtime. No wall time from previous runs."""
    def __init__(self, conn, pairs, cached):
        durations = dict(conn.execute("SELECT scene_id,duration FROM scenes"))
        ids = {i for pair in pairs for i in pair} - set(cached)
        self.pending = {i: max(1, durations.get(i) or 0) for i in ids}
        self.remaining = sum(self.pending.values())
        self.unknown = sum(not durations.get(i) for i in ids)
        self.elapsed = self.decoded = self.samples = 0

    def pair(self,conn,a,b,cfg,ffmpeg,deep):
        """Only parallelize two new inputs of this exact pair, never queue ahead."""
        if (a==b or a not in self.pending or b not in self.pending or
                _acceleration(conn) in ("off","remote","remote-hevc") or _budget(_resources())[1]<2 or
                _meta_get(conn,"pause_for") or (_acceleration(conn)=="auto" and _gpu(ffmpeg))):
            return deep(a),deep(b)
        row=conn.execute("SELECT path,duration FROM scenes WHERE scene_id=?",(b,)).fetchone()
        if not row or not os.path.isfile(row["path"] or ""):
            return deep(a),deep(b)
        from concurrent.futures import ThreadPoolExecutor
        path,duration=row
        def second():
            # No SQLite or shared cache access from the decoder thread.
            def progress(position):
                pass
            progress.duration=duration
            progress.acceleration="cpu"
            progress.parallel=True
            timeline=_ffmpeg_timeline(path,cfg["deep_interval_s"],ffmpeg,
                                      _decode_timeout(cfg,duration),progress)
            return [(i,t,h) for i,(t,h) in enumerate(timeline)]
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.partner=b
            self.future=pool.submit(second)
            try:
                return deep(a),deep(b)
            finally:
                self.partner=self.future=None

    def decode(self, sid, fn):
        start = time.perf_counter()
        value = fn()
        if sid in self.pending:
            seconds = self.pending.pop(sid)
            self.remaining -= seconds
            if value:
                self.samples += 1
                self.elapsed += time.perf_counter() - start
                self.decoded += seconds
        return value

    def fields(self):
        eta = None
        if self.samples >= 3 and not self.unknown and self.pending:
            eta = round(self.remaining * self.elapsed / self.decoded)
        return dict(eta_seconds=eta, pending_files=len(self.pending))


def _failure_reason(conn, sid, value):
    if value == []:
        return "empty"
    last = _meta_get(conn, "decode_failure")
    return last[1] if last and last[0] == sid else "unknown"


def _confirm_match(x, y, cfg):
    # Keep the existing fast-index matcher. Never confirm on a single sample.
    return _match_pair(x,y,cfg) if min(len(x),len(y))>=2 else None


def _estimated_segments(estimate,conn,sid,cfg,ffmpeg,cache):
    args=(conn,sid,cfg,ffmpeg,cache)
    if getattr(estimate,"partner",None):
        return _deep_segments(*args,estimate=estimate)
    return _deep_segments(*args)


def _deep_segments(conn, sid, cfg, ffmpeg, cache, estimate=None):
    """Deep-fingerprint a scene on demand (cached), for hybrid confirm. Falls
    back to None if it can't (caller then keeps the fast timeline)."""
    if sid in cache:
        return cache[sid]
    row = conn.execute("SELECT path,duration FROM scenes WHERE scene_id=?", (sid,)).fetchone()
    try:
        partner = getattr(estimate,"partner",None)
        if partner==sid:
            cache[sid]=estimate.future.result()
            return cache[sid]
        progress=_decode_progress(conn,sid,row["duration"]) if row else None
        if progress and partner:
            progress.parallel=True
        tl = _ffmpeg_timeline(row["path"], cfg["deep_interval_s"], ffmpeg,
                              _decode_timeout(cfg, row["duration"]),
                              progress) if row else []
        segs = [(i, t, h) for i, (t, h) in enumerate(tl)]
    except Exception as e:
        _log(f"deep-confirm scene {sid} failed: {e}")
        segs = None
        reason = "timeout" if "timed out" in str(e) else (
            "missing" if "file not found" in str(e) else "decoder")
        _meta_set(conn, "decode_failure", [sid, reason])
    cache[sid] = segs
    return segs


def _persist_group(conn, lo, hi, res):
    scene_a, scene_b = (hi, lo) if res["swap"] else (lo, hi)
    conn.execute(
        "INSERT INTO groups (level, scene_a, scene_b, confidence, coverage_a, "
        "coverage_b, runs_json, applied, created_at) VALUES (?,?,?,?,?,?,?,0,?)",
        (res["level"], scene_a, scene_b, res["confidence"], res["coverage_a"],
         res["coverage_b"], json.dumps(res["ranges"]), time.time()),
    )


def _match_and_classify(conn, cfg, server_connection=None, ffmpeg=None, active=None):
    """Find candidate pairs, align + classify, persist groups. Returns count.

    Scales to large libraries by NOT deep-decoding speculatively:
      1. Shortlist candidate pairs (bounded — see _candidate_pairs).
      2. Fast-classify every same-space pair on the (cheap, in-memory) index
         timelines — no ffmpeg.
      3. Hybrid only: deep-fingerprint just the *hits* (and a bounded set of
         cross-space candidates) to refine ranges / reject sprite coincidences.
    The old code deep-confirmed every candidate pair up front, which was O(pairs)
    ffmpeg decodes — infeasible at thousands of scenes.
    """
    def report(done, total):
        _set_status(conn, phase="shortlisting", shortlist_done=done, shortlist_total=total)
        _progress(0.72 + 0.08 * done / max(1, total))

    fast_segs = _load_segments(conn, active)
    pairs = _candidate_pairs(fast_segs, cfg, report)
    hybrid = cfg.get("mode") == "hybrid" and bool(ffmpeg)
    # Hash space per scene ('fast' sprite vs 'deep' ffmpeg) — not directly
    # comparable, so same-space pairs are fast-classified; cross-space pairs are
    # only resolvable by deep-confirm (hybrid).
    modes = {r["scene_id"]: r["mode"]
             for r in conn.execute("SELECT scene_id, mode FROM scenes")}
    total = len(pairs)
    _set_status(conn, phase="matching", pairs_total=total, pairs_done=0)
    _log(f"matching: {len(fast_segs)} scenes, {total} candidate pairs")

    # Pass 1 — fast-classify (no ffmpeg).
    hits = []   # [(lo, hi, fast_result)]
    cross = []  # cross-space pairs deferred to deep-confirm (hybrid)
    for i, (lo, hi) in enumerate(pairs):
        if i and i % 1000 == 0:
            _set_status(conn, pairs_done=i)
            _progress(0.80 + 0.12 * i / total)
        if modes.get(lo) != modes.get(hi):
            if hybrid:
                cross.append((lo, hi))
            continue
        res = _match_pair(fast_segs[lo], fast_segs[hi], cfg)
        if res:
            hits.append((lo, hi, res))
    _progress(0.92)
    _set_status(conn, pairs_done=total)
    _log(f"fast-classify: {len(hits)} hits, {len(cross)} cross-space deferred")

    results = {(lo, hi): res for lo, hi, res in hits}  # default to fast result

    # Pass 2 — hybrid deep-confirm (bounded ffmpeg). Refine hits to precise
    # ranges and drop sprite-only coincidences; resolve a capped set of
    # cross-space candidates.
    if hybrid:
        ordered = [(a,b) for a,b,_ in sorted(hits,key=lambda x:-x[2]["confidence"])]
        todo = ordered + cross[:cfg["max_deep_pairs"]]
        dropped = max(0,len(cross)-cfg["max_deep_pairs"])
        return _full_confirm(conn,cfg,ffmpeg,todo,results,dropped)
    return _publish_full(conn,results)


class FullPause(Exception):
    """Unwind to the nearest complete pair or the indexing pass."""


def _park_full(conn, plan):
    # Commit the cursor, results, cache and visible pause as a single transaction.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        st = _meta_get(conn,"scan_status")
        if st.get("worker_pid") != os.getpid():
            raise PdcError("Scan ownership changed")
        if plan:
            st.update(phase="confirming", confirmed=plan["cursor"], confirm_total=len(plan["todo"]),
                      deep_scenes=len(plan["cache"]))
        st.update(full_scan=True, checkpoint_ready=True, parked=True, paused=True,
                  running=True, worker_pid=None, updated_at=time.time())
        conn.executemany("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)",
                         [("full_checkpoint",json.dumps({"status":st,"plan":plan})),
                          ("scan_status",json.dumps(st)),("pause_for","null")])


def _full_plan(conn,cfg,todo,results,dropped,cursor,cache,elapsed):
    ids = {i for pair in todo for i in pair}
    files = {str(i):[h,path] for i,h,path in conn.execute(
        "SELECT scene_id,file_hash,path FROM scenes") if i in ids}
    return dict(cfg=cfg,todo=todo,results=[[a,b,r] for (a,b),r in results.items()],
                dropped=dropped,cursor=cursor,cache=cache,elapsed=elapsed,files=files)


def _resume_full(conn,sc,saved):
    plan = saved["plan"]
    cfg = _get_config(conn)
    if cfg != plan["cfg"]:
        raise PdcError("Settings changed. Restore the original confirmation settings.")
    indexed = {str(i):[h,path] for i,h,path in conn.execute("SELECT scene_id,file_hash,path FROM scenes")}
    scenes = _enumerate_scenes(sc)
    if not scenes:
        raise PdcError("Cannot verify current videos")
    valid = set()
    for scene in scenes:
        sid = str(scene["id"])
        old = plan["files"].get(sid)
        if (old and old == indexed.get(sid) and old[1]==scene["path"]
                and (old[0] or "").startswith(_file_hash(scene)+"|")):
            valid.add(int(sid))
    ffmpeg,_ = _ffmpeg_paths(cfg)
    if not ffmpeg:
        raise PdcError("FFmpeg unavailable")
    return _full_confirm(conn,cfg,ffmpeg,plan["todo"],
        {(a,b):r for a,b,r in plan["results"] if a in valid and b in valid},
        plan["dropped"],plan["cursor"],{int(k):v for k,v in plan["cache"].items() if int(k) in valid},
        plan["elapsed"],valid)


def _full_confirm(conn,cfg,ffmpeg,todo,results,dropped,cursor=0,cache=None,elapsed=0,valid=None):
    cache = {} if cache is None else cache
    start = time.monotonic()
    limit = cfg["max_deep_seconds"]
    blocked = {r[0] for r in conn.execute("SELECT scene_id FROM ignored_media")}
    ignored = set(map(tuple,conn.execute("SELECT lo,hi FROM ignored_pairs")))
    preview = Preview(conn)
    import reconfirm
    estimate = DecodeEstimate(conn, (pair for pair in todo[cursor:] if not blocked.intersection(pair)
                              and tuple(sorted(pair)) not in ignored and (valid is None or set(pair)<=valid)), cache)
    failures = {}
    failed_pairs = []
    for pair in todo[:cursor]:
        if any(i in cache and not cache[i] for i in pair):
            failed_pairs.append(pair)
            failures.update({i:"unknown" for i in pair if i in cache and not cache[i]})
    stopped = None
    try:
        _set_status(conn,phase="confirming",confirm_total=len(todo),confirmed=cursor,deep_scenes=len(cache),**estimate.fields())
        for i in range(cursor,len(todo)):
            a,b = todo[i]
            if limit and elapsed+time.monotonic()-start > limit:
                stopped = "time-budget"
                break
            if (a in blocked or b in blocked or tuple(sorted((a,b))) in ignored or
                    (valid is not None and (a not in valid or b not in valid))):
                cursor = i+1
                continue
            if len(cache)>=cfg["max_deep_scenes"] and a not in cache and b not in cache:
                stopped = "scene-budget"
                cursor = i+1
                continue
            def deep(sid):
                val = estimate.decode(sid, lambda: _estimated_segments(estimate,conn,sid,cfg,ffmpeg,cache))
                if not val and sid not in failures:
                    failures[sid] = _failure_reason(conn,sid,val)
                return val
            x, y = estimate.pair(conn,a,b,cfg,ffmpeg,deep)
            if not x or not y:
                failed_pairs.append((a,b))
            res = None
            if x and y:
                res = _confirm_match(x,y,cfg)
                if res:
                    results[a,b] = res
                else:
                    results.pop((a,b),None)
            cursor = i+1
            preview.add(a,b,res,cursor,len(todo))
            if cursor%5==0 or cursor<=5 or _meta_get(conn,"pause_for"):
                _progress(0.92+0.07*cursor/max(1,len(todo)))
                _set_status(conn,confirmed=cursor,deep_scenes=len(cache),
                            confirm_failed=len(failed_pairs), **estimate.fields())
        reconfirm.save_report(conn,failed_pairs,failures,cfg,False)
        _set_status(conn,confirmed=cursor,deep_scenes=len(cache),confirmation_stop=stopped,
                    cross_dropped=dropped,confirm_failed=len(failed_pairs),**estimate.fields())
    except FullPause:
        _park_full(conn,_full_plan(conn,cfg,todo,results,dropped,cursor,cache,elapsed+time.monotonic()-start))
        raise ConfirmationParked()
    return _publish_full(conn,results)


def _publish_full(conn,results):
    # No commit between clearing the old snapshot and publishing the new one.
    with conn:
        conn.execute("DELETE FROM groups")
        for (lo, hi), res in results.items():
            _persist_group(conn, lo, hi, res)
    _log(f"matching: {len(results)} groups")
    return len(results)


def _clusters(conn, rows=None, gone=()):
    """Group the pairwise matches into clusters keyed by the LARGEST video.

    Pairwise groups form a graph (longer↔shorter). We take connected components;
    in each, the parent = the longest scene (by duration), and every other scene
    is a 'member' clip shown under it with its relationship level — so one box
    shows a long video and all the cuts/parts/dups of it. Returns clusters sorted
    by member count. gone: scenes deleted from Stash since the scan, left out.
    """
    from collections import defaultdict

    if rows is None:
        rows = [dict(r) for r in conn.execute(
            "SELECT level, scene_a, scene_b, confidence, coverage_b, runs_json FROM groups")]
    ignored = set(map(tuple, conn.execute("SELECT lo,hi FROM ignored_pairs")))
    blocked = {r[0] for r in conn.execute("SELECT scene_id FROM ignored_media")} | set(gone)
    rows = [r for r in rows if r["scene_a"] not in blocked and r["scene_b"] not in blocked
            and tuple(sorted((r["scene_a"],r["scene_b"]))) not in ignored]
    if not rows:
        return []

    parent = {}

    def find(x):
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:  # path compression
            parent[x], x = root, parent[x]
        return root

    def union(a, b):
        parent[find(a)] = find(b)

    edge_by_pair, strongest = {}, {}
    for r in rows:
        union(r["scene_a"], r["scene_b"])
        edge_by_pair[(r["scene_a"], r["scene_b"])] = r
        for sid in (r["scene_a"], r["scene_b"]):
            if sid not in strongest or r["confidence"] > strongest[sid]["confidence"]:
                strongest[sid] = r

    meta = {r["scene_id"]: dict(r) for r in conn.execute(
        "SELECT scene_id, title, path, duration FROM scenes")}

    comps = defaultdict(set)
    for r in rows:
        comps[find(r["scene_a"])].add(r["scene_a"])
        comps[find(r["scene_a"])].add(r["scene_b"])

    order = {"DUPLICATE": 0, "PART": 1, "CUT": 2}
    clusters = []
    for members in comps.values():
        parent_sid = max(members, key=lambda s: (meta.get(s, {}).get("duration") or 0, s))
        kids = []
        for s in members:
            if s == parent_sid:
                continue
            edge = edge_by_pair.get((parent_sid, s)) or strongest.get(s)
            kids.append({
                "scene_id": s,
                "meta": meta.get(s),
                "level": edge["level"] if edge else None,
                "confidence": edge["confidence"] if edge else None,
                "coverage_b": edge["coverage_b"] if edge else None,
                "runs": json.loads(edge["runs_json"] or "[]") if edge else [],
            })
        kids.sort(key=lambda c: (order.get(c["level"], 3), -(c["confidence"] or 0)))
        clusters.append({
            "edges": [dict(a=a, b=b, runs=json.loads(r["runs_json"] or "[]"), level=r["level"], confidence=r["confidence"])
                      for (a, b), r in edge_by_pair.items() if a in members],
            "parent": {"scene_id": parent_sid, "meta": meta.get(parent_sid)},
            "members": kids,
            "size": len(kids),
        })
    clusters.sort(key=lambda c: -c["size"])
    return clusters


# --------------------------------------------------------------------------- #
# Images: native-phash near-dup detection + similar-image galleries
# --------------------------------------------------------------------------- #
def _hex_phash(s):
    """Stash stores an image phash as a 16-hex-char (64-bit) string -> uint."""
    try:
        return int(s, 16) & _MASK64
    except (TypeError, ValueError):
        return None


def _enumerate_images(server_connection):
    """Page through findImages -> [{id,title,w,h,size,phash,gallery_ids}] (phash only)."""
    query = """
    query($page:Int!){
      findImages(filter:{per_page:200, page:$page, sort:"id", direction:ASC}){
        count
        images{
          id title
          galleries{ id }
          visual_files{ ... on ImageFile { width height size fingerprints{ type value } } }
        }
      }
    }
    """
    out, page = [], 1
    while True:
        block = (_gql_data(server_connection, query, {"page": page}) or {}).get("findImages") or {}
        imgs = block.get("images") or []
        if not imgs:
            break
        for im in imgs:
            vf = im.get("visual_files") or []
            f0 = vf[0] if vf else {}
            ph = None
            for fp in (f0.get("fingerprints") or []):
                if fp.get("type") == "phash":
                    ph = _hex_phash(fp.get("value"))
            if ph is None:
                continue
            out.append({
                "id": int(im["id"]), "title": im.get("title") or "",
                "w": f0.get("width") or 0, "h": f0.get("height") or 0,
                "size": f0.get("size") or 0, "phash": ph,
                "gallery_ids": [int(g["id"]) for g in (im.get("galleries") or [])],
            })
        if len(out) >= (block.get("count") or 0):
            break
        page += 1
    return out


def _popcount64(arr):
    """Vectorized popcount over a numpy uint64 array (Hamming weight)."""
    import numpy as np
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(arr)
    x = arr.astype(np.uint64)
    x = x - ((x >> np.uint64(1)) & np.uint64(0x5555555555555555))
    x = (x & np.uint64(0x3333333333333333)) + ((x >> np.uint64(2)) & np.uint64(0x3333333333333333))
    x = (x + (x >> np.uint64(4))) & np.uint64(0x0F0F0F0F0F0F0F0F)
    return (x * np.uint64(0x0101010101010101)) >> np.uint64(56)


def _image_edges(images, cfg):
    """Exact pairwise Hamming (vectorized) -> (dup_edges, neighbour_edges) as
    (idx_a, idx_b, distance). Neighbour edges include dup edges (a dup is also a
    neighbour) so they connect the similar-cluster graph."""
    import numpy as np
    dup_t, nb_t = cfg["image_dup_hamming"], cfg["image_neighbour_hamming"]
    arr = np.array([im["phash"] for im in images], dtype=np.uint64)
    n = len(arr)
    dup, nb = [], []
    for i in range(n - 1):
        d = _popcount64(arr[i] ^ arr[i + 1:])
        for jr in np.nonzero(d <= nb_t)[0]:
            j, dist = i + 1 + int(jr), int(d[jr])
            nb.append((i, j, dist))
            if dist <= dup_t:
                dup.append((i, j, dist))
    return dup, nb


def _components(edges):
    """Connected components (union-find) over (a, b, _) edges -> list of index sets."""
    from collections import defaultdict
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    for a, b, _d in edges:
        parent[find(a)] = find(b)
    comp = defaultdict(set)
    for a, b, _d in edges:
        comp[find(a)].add(a)
        comp[find(a)].add(b)
    return list(comp.values())


def _create_gallery(server_connection, cfg, image_ids):
    """Create a gallery and add the images. Returns the gallery id (or None)."""
    title = f"{cfg['gallery_prefix']} ({len(image_ids)})"
    data = _gql_data(
        server_connection,
        "mutation($i:GalleryCreateInput!){galleryCreate(input:$i){id}}",
        {"i": {"title": title}},
    )
    gid = (data.get("galleryCreate") or {}).get("id")
    if not gid:
        return None
    _gql_data(
        server_connection,
        "mutation($g:ID!,$ids:[ID!]!){addGalleryImages(input:{gallery_id:$g,image_ids:$ids})}",
        {"g": gid, "ids": [str(i) for i in image_ids]},
    )
    return gid


def _scan_images(conn, server_connection, cfg):
    """Enumerate images, find near-dups (keep-one) and similar clusters (galleries).

    Gallery creation is gated by gallery_dry_run (default ON) so a first run only
    reports what it WOULD create. skip_in_gallery + dry-run make it idempotent.
    """
    _set_image_status(conn, running=True, phase="img-enumerate", worker_pid=os.getpid())
    images = _enumerate_images(server_connection)
    # "Skip this gallery": drop images in excluded galleries from the whole scan.
    exclude = set(cfg.get("gallery_exclude_ids") or [])
    if exclude:
        before = len(images)
        images = [im for im in images if not (set(im["gallery_ids"]) & exclude)]
        _log(f"images: excluded {before - len(images)} in galleries {sorted(exclude)}")
    _set_image_status(conn, images_total=len(images), phase="img-matching")
    _progress(0.35)
    _log(f"images: {len(images)} with phash")
    if len(images) < 2:
        with conn:
            conn.execute("DELETE FROM image_groups")
        _meta_set(conn, "image_summary", {"images": len(images), "dup_pairs": 0, "similar_clusters": 0,
                                         "finished_at": time.time()})
        _set_image_status(conn, running=False, phase="done", finished_at=time.time(),
                    image_dups=0, similar_clusters=0, galleries_created=0)
        return

    dup_edges, nb_edges = _image_edges(images, cfg)

    # 2) similar (non-identical) clusters -> Stash galleries
    if cfg["gallery_skip_in_gallery"]:
        nb_edges = [(a, b, d) for a, b, d in nb_edges
                    if not images[a]["gallery_ids"] and not images[b]["gallery_ids"]]
    clusters = [c for c in _components(nb_edges) if len(c) >= cfg["image_min_cluster"]]
    planned = [[images[i]["id"] for i in c] for c in clusters]

    created, galleries = 0, []
    if not cfg["gallery_dry_run"]:
        _set_image_status(conn, phase="img-galleries")
        for ids in planned[: cfg["gallery_max_create"]]:
            try:
                gid = _create_gallery(server_connection, cfg, ids)
                if gid:
                    created += 1
                    galleries.append(gid)
            except Exception as ex:
                _log(f"gallery create failed: {ex}")
            if created % 10 == 0:
                _set_image_status(conn, galleries_created=created)

    # 1) near-duplicate pairs -> keep-one-flag-rest (stored for the UI)
    with conn:
        conn.execute("DELETE FROM image_groups")
        conn.executemany(
            "INSERT INTO image_groups (image_a, image_b, distance, created_at) "
            "VALUES (?,?,?,?)",
            [(images[a]["id"], images[b]["id"], d, time.time()) for a, b, d in dup_edges],
        )

    _meta_set(conn, "image_summary", {
        "images": len(images), "dup_pairs": len(dup_edges),
        "similar_clusters": len(clusters), "planned_galleries": len(planned),
        "galleries_created": created, "dry_run": cfg["gallery_dry_run"],
        "finished_at": time.time(),
        "cluster_sizes": sorted((len(p) for p in planned), reverse=True)[:20],
    })
    _progress(1.0)
    _set_image_status(conn, running=False, phase="done", finished_at=time.time(),
                image_dups=len(dup_edges), similar_clusters=len(clusters),
                galleries_created=created)
    _log(f"images: {len(dup_edges)} dup-pairs, {len(clusters)} similar clusters, "
         f"{created} galleries created (dry_run={cfg['gallery_dry_run']})")
    _plog("i", f"Image scan complete: {len(dup_edges)} dup-pairs, {len(clusters)} "
               f"similar clusters, {created} galleries (dry_run={cfg['gallery_dry_run']})")


def _worker_loop_images(server_connection):
    _log(f"image worker started pid={os.getpid()}")
    conn = _connect()
    try:
        cfg = _get_config(conn)
        _scan_images(conn, server_connection, cfg)
    except Exception as ex:
        _log(f"image worker error: {type(ex).__name__}: {ex}")
        try:
            _set_image_status(conn, running=False, phase="error", error=str(ex))
        except Exception:
            pass
    finally:
        conn.close()
    _log("image worker finished")


def _image_clusters(conn, server_connection, max_distance=None):
    """Cluster near-duplicate image pairs into keep-one groups, enriched with
    image meta (title/dimensions/date) fetched from Stash.

    max_distance filters the stored pairs at VIEW time, so tightening the
    threshold (down to 0 = pixel-perfect phash match) applies instantly with
    no re-scan. Pairs looser than the scan-time threshold don't exist in the
    store, so raising it beyond that still needs a re-scan.
    """
    rows = [dict(r) for r in conn.execute(
        "SELECT image_a, image_b, distance FROM image_groups")]
    if max_distance is not None:
        rows = [r for r in rows if r["distance"] <= max_distance]
    if not rows:
        return []
    ids = sorted({r[k] for r in rows for k in ("image_a", "image_b")})
    meta = {}
    if server_connection:
        found = _still_there(server_connection, "image", ids,
                             "id title created_at visual_files{ ... on ImageFile { width height size path }"
                             " ... on VideoFile { width height size path }}")
        for im in found.values():
            vf = (im.get("visual_files") or [{}])[0]
            meta[int(im["id"])] = {
                "title": im.get("title") or "", "w": vf.get("width") or 0,
                "h": vf.get("height") or 0, "size": vf.get("size") or 0,
                "date": im.get("created_at") or "",
                "files": [f["path"] for f in im.get("visual_files") or [] if f.get("path")],
            }
        # An image removed from Stash since the scan is not a duplicate any more.
        gone = [i for i in ids if i not in meta]
        if gone:
            rows = [r for r in rows if r["image_a"] in meta and r["image_b"] in meta]
            _forget_images(conn, gone)
    comps = _components([(r["image_a"], r["image_b"], r["distance"]) for r in rows])
    # Tightest edge per image - lets the UI show which matches are exact (0).
    mind = {}
    for r in rows:
        for k in ("image_a", "image_b"):
            i = r[k]
            if i not in mind or r["distance"] < mind[i]:
                mind[i] = r["distance"]
    clusters = []
    for c in comps:
        parent = max(c, key=lambda i: (meta.get(i, {}).get("w", 0) * meta.get(i, {}).get("h", 0),
                                       meta.get(i, {}).get("size", 0), i))
        clusters.append({
            "parent": {"image_id": parent, "meta": meta.get(parent), "d": mind.get(parent)},
            "members": [{"image_id": i, "meta": meta.get(i), "d": mind.get(i)}
                        for i in c if i != parent],
            "size": len(c) - 1,
        })
    clusters.sort(key=lambda c: -c["size"])
    return clusters


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
def action_check(args):
    """Health/version check + environment report (smoke-test target)."""
    conn = _connect()
    try:
        cfg = _get_config(conn)
    finally:
        conn.close()
    ffmpeg, ffprobe = _ffmpeg_paths(cfg)
    return {
        "version": VERSION,
        "plugin": PLUGIN_ID,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "db": _db_path(),
        "deps": {
            "requests": _dep_available("requests"),
            "numpy": _dep_available("numpy"),
            "PIL": _dep_available("PIL"),
        },
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
    }


def _ui_settings(conn):
    cfg = _get_config(conn)
    cfg["acceleration"] = _acceleration(conn)
    cfg["remote_access"] = _remote_access(conn)
    cfg["temporary_trash"] = (_meta_get(conn, "config", {}) or {}).get("temporary_trash", True) is not False
    return cfg


def action_get_config(args):
    conn = _connect()
    try:
        return _ui_settings(conn)
    finally:
        conn.close()


def action_reset_config(args):
    """Drop every saved override and return the defaults."""
    conn = _connect()
    try:
        _meta_set(conn, "config", {})
        return _ui_settings(conn)
    finally:
        conn.close()


def action_set_config(args):
    """Persist config overrides. Accepts a subset of DEFAULT_CONFIG keys."""
    updates = args.get("config") or {}
    if not isinstance(updates, dict):
        raise PdcError("config must be an object")
    unknown = set(updates) - set(DEFAULT_CONFIG) - {"temporary_trash","acceleration","remote_access"}
    if unknown:
        raise PdcError(f"unknown config keys: {sorted(unknown)}")
    if "acceleration" in updates and updates["acceleration"] not in ("auto","cpu","off","remote","remote-hevc"):
        raise PdcError("Invalid acceleration mode")
    if "remote_access" in updates and updates["remote_access"] not in ("shared","transfer"):
        raise PdcError("Invalid remote access mode")
    if "temporary_trash" in updates and type(updates["temporary_trash"]) is not bool:
        raise PdcError("Expected a boolean for temporary_trash")
    budget = updates.get("max_deep_seconds", 0)
    if type(budget) is not int or budget < 0:
        raise PdcError("max_deep_seconds must be a non-negative integer")
    bc = updates.get("band_count")
    if bc is not None and (not isinstance(bc, int) or bc < 2 or bc > 32 or 64 % bc != 0):
        raise PdcError("band_count must be an integer that divides 64 and is >= 2 "
                       "(e.g. 2, 4, 8, 16, 32)")
    if "mode" in updates and updates["mode"] not in ("fast", "deep", "hybrid"):
        raise PdcError("mode must be 'fast', 'deep', or 'hybrid'")
    if "gallery_exclude_ids" in updates:
        v = updates["gallery_exclude_ids"]
        if not isinstance(v, list) or not all(isinstance(x, int) for x in v):
            raise PdcError("gallery_exclude_ids must be a list of integer gallery ids")
    conn = _connect()
    try:
        saved = _meta_get(conn, "config", {}) or {}
        saved.update(updates)
        _meta_set(conn, "config", saved)
        return _ui_settings(conn)
    finally:
        conn.close()


class ConfirmationParked(Exception):
    """Cooperative pause after SQLite committed the last completed work."""


def _pause_point(conn, st):
    if not st.get("running") or st.get("worker_pid") != os.getpid() or st.get("scope") != "video":
        return
    if st.get("reconfirm") and st.get("phase") in ("starting", "enumerating"):
        return      # a few seconds, then the shortlist stops by itself
    while _meta_get(conn, "pause_for") == st.get("started_at") and st.get("started_at"):
        if st.get("full_scan"):
            raise FullPause()
        # A shortlist has nothing to save: it starts again on Resume. Waiting inside it
        # would keep every action on the videos locked for as long as the pause.
        if st.get("reconfirm") and (st.get("phase") == "shortlisting" or
                st.get("checkpoint_ready") and st.get("phase") == "confirming"):
            st.update(parked=True, paused=True, worker_pid=None)
            _meta_set(conn,"scan_status",st)
            raise ConfirmationParked()
        if not st.get("paused"):
            st["paused"] = True
            _meta_set(conn, "scan_status", st)
        time.sleep(0.5)
        if _meta_get(conn, "scan_status", {}).get("started_at") != st["started_at"]:
            raise PdcError("Worker no longer owns this scan")
    if st.pop("paused", False):
        _meta_set(conn, "scan_status", st)


def action_pause(args):
    conn = _connect()
    try:
        st = action_scan_status({})
        if not st.get("running") or st.get("scope") != "video" or not st.get("worker_alive"):
            raise PdcError("No active video job")
        if st.get("external_pause"):
            raise PdcError("Worker suspended outside Stash. Resume it from the host.")
        if type(args.get("paused")) is not bool:
            raise PdcError("Expected paused boolean")
        _meta_set(conn, "pause_for", st["started_at"] if args["paused"] else None)
        return action_scan_status({})
    finally:
        conn.close()


class Preview:
    """Expose confirmed pairs separately from the last committed result."""
    def __init__(self, conn):
        self.conn = conn
        self.rows = []
        self.last = time.perf_counter()
        self.start = _meta_get(conn, "scan_status", {}).get("started_at")

    def add(self, a, b, res, n, total):
        if isinstance(res, dict):
            if res["swap"]:
                a, b = b, a
            self.rows.append(dict(scene_a=a, scene_b=b, level=res["level"],
                                  confidence=res["confidence"], coverage_b=res["coverage_b"],
                                  runs_json=json.dumps(res["ranges"])))
        if n % 20 == 0 or n == total or time.perf_counter() - self.last >= 300:
            _meta_set(self.conn, "preview", dict(start=self.start, rows=self.rows))
            _set_status(self.conn, preview_revision=n)
            self.last = time.perf_counter()


def _occupied(st):
    if st.get("parked"):
        return True
    return st.get("running") and (_pid_alive(st.get("worker_pid")) or
        (st.get("phase") in ("starting", "img-starting") and time.time() - st["started_at"] < 30))


def action_retry_failed(args):
    import reconfirm
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old = _meta_get(conn,"scan_status",{})
        if not _SERVER_CONNECTION or _occupied(old) or old.get("phase") != "done":
            raise PdcError("Wait for confirmation to finish")
        report = reconfirm.report_for(conn, old)
        sid = int(args.get("scene_id") or 0)
        if not report or (sid and str(sid) not in report["reasons"]):
            raise PdcError("No matching failure")
        if args.get("started_at") != old.get("started_at"):
            raise PdcError("Results changed. Refresh first.")
        conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)",
                     ("retry_request",json.dumps(dict(previous=old,report=report,scene_id=sid))))
        _set_status(conn, phase="starting", running=True, retrying=True)
        conn.commit()
        try:
            return dict(started=True,worker_pid=_spawn_worker(_SERVER_CONNECTION,"retry"))
        except Exception:
            _meta_set(conn,"scan_status",old)
            raise
    finally:
        conn.close()


def action_reconfirm(args):
    if not _SERVER_CONNECTION:
        raise PdcError("Stash connection required")
    conn = _connect()
    try:
        cfg = _get_config(conn)
        conn.execute("BEGIN IMMEDIATE")
        old = _meta_get(conn, "scan_status", {})
        if _occupied(old) and not (old.get("parked") and args.get("resume") is True):
            raise PdcError("A job is already running")
        if old.get("parked") and old.get("full_scan"):
            saved = _meta_get(conn,"full_checkpoint")
            if not saved or saved["status"]["started_at"] != old["started_at"]:
                raise PdcError("Full scan checkpoint unavailable")
            _set_status(conn,phase="starting",running=True,full_scan=True)
            try:
                pid = _spawn_worker(_SERVER_CONNECTION,"resume_full")
            except Exception:
                _meta_set(conn,"scan_status",old)
                raise
            return {"started":True,"worker_pid":pid}
        if cfg["mode"] != "hybrid":
            raise PdcError("Choose Hybrid mode first")
        if not _dep_available("numpy"):
            raise PdcError("NumPy unavailable. Install a compatible version before confirmation.")
        ffmpeg, _ = _ffmpeg_paths(cfg)
        if not ffmpeg or not shutil.which(ffmpeg):
            raise PdcError("FFmpeg unavailable. Check your executable path.")
        resume = args.get("resume") is True
        if resume and (not old.get("reconfirm") or old.get("phase") == "done"):
            raise PdcError("No interrupted confirmation")
        if resume and not os.path.isfile(_db_path()+".reconfirm.sqlite"):
            raise PdcError("Checkpoint unavailable. Existing results preserved.")
        _set_status(conn, phase="starting", running=True, reconfirm=True)
        try:
            pid = _spawn_worker(_SERVER_CONNECTION, "resume" if resume else "reconfirm")
        except Exception:
            _set_status(conn, phase="error", running=False, error="Could not start confirmation")
            raise
        return {"started": True, "worker_pid": pid}
    finally:
        conn.close()


def _recheck(sc, resume):
    import reconfirm
    conn = _connect()
    cp = _db_path() + ".reconfirm.sqlite"
    try:
        _set_status(conn, running=True, phase="enumerating", worker_pid=os.getpid(), reconfirm=True)
        indexed = {i: (h, path) for i, h, path in conn.execute(
            "SELECT scene_id,file_hash,path FROM scenes WHERE n_segments > 0")}
        active = set()
        for scene in _enumerate_scenes(sc):
            h, path = indexed.get(scene["id"], ("", None))
            if scene["path"] == path and (h or "").startswith(_file_hash(scene) + "|"):
                active.add(scene["id"])
        if not active:
            raise PdcError("No unchanged indexed scenes")
        if resume and not os.path.isfile(cp):
            raise PdcError("Checkpoint unavailable. Start a fresh confirmation.")
        if not resume:
            with sqlite3.connect(cp) as cache:
                cache.executescript("DROP TABLE IF EXISTS inputs; DROP TABLE IF EXISTS job; DROP TABLE IF EXISTS result; DROP TABLE IF EXISTS cache;")
            cache.close()
        reconfirm.reconfirm(conn, active, cp, owned=True)
    except Exception as exc:
        # Another job may have taken over since: its status is not ours to change.
        if _meta_get(conn, "scan_status", {}).get("worker_pid") == os.getpid():
            _set_status(conn, running=False, phase="error", error=str(exc))
    finally:
        conn.close()


def _process_paused(pid):
    """Linux reports stopped workers as alive. Never signal them here."""
    if sys.platform.startswith("linux") and pid:
        try:
            with open(f"/proc/{int(pid)}/status", encoding="utf-8", errors="replace") as stream:
                return any(line.startswith("State:") and line.split()[1] in ("T", "t")
                           for line in stream)
        except (OSError, ValueError, TypeError, IndexError):
            pass
    return False


def action_scan_status(args):
    conn = _connect()
    try:
        st = _meta_get(conn, "scan_status", {}) or {}
        st["pause_pending"] = bool(st.get("started_at") and _meta_get(conn, "pause_for") == st["started_at"])
        st["worker_alive"] = _pid_alive(st.get("worker_pid"))
        st["image"] = _image_status(conn)
        if st.get("confirm_failed") and st.get("phase") == "done":
            import reconfirm
            st["failed_files"] = reconfirm.rows(conn, st)
        if st.get("parked"):
            st.update(running=True, paused=True, pause_pending=False)
            return st
        decode = _meta_get(conn, "decode_progress")
        if st.get("running") and decode and decode["pid"] == st.get("worker_pid") and decode["updated_at"] >= st.get("started_at",0):
            st["decode"] = decode
        if st.get("running") and st["worker_alive"] and _process_paused(st["worker_pid"]):
            st.update(paused=True, external_pause=True)
        if st.get("running") and not st.get("worker_pid") and time.time() - st.get("started_at", 0) > 30:
            st.update(running=False, phase="interrupted")
        if st.get("running") and st.get("worker_pid") and not st["worker_alive"]:
            st.update(running=False, phase="interrupted")
        return st
    finally:
        conn.close()


def action_scan(args):
    """Start a (detached) library scan. Returns immediately with the worker pid.

    Phase 1: enumerate scenes + record counts. Fingerprint/match land in later
    phases via the _worker_loop pipeline.
    """
    conn = _connect()
    try:
        st = _meta_get(conn, "scan_status", {}) or {}
        if _occupied(st):
            return {"started": False, "reason": "already running", "status": st}
        if not _SERVER_CONNECTION:
            raise PdcError("no server_connection (run inside Stash)")
        _set_status(
            conn, running=True, phase="starting", scenes_done=0, scenes_total=0,
            groups=0, error=None, started_at=time.time(), worker_pid=None,
        )
    finally:
        conn.close()

    try:
        pid = _spawn_worker(_SERVER_CONNECTION)
    except Exception as e:
        # Don't leave status stuck at running=True with no worker.
        conn = _connect()
        try:
            _set_status(conn, running=False, phase="error", error=f"spawn failed: {e}")
        finally:
            conn.close()
        raise PdcError(f"failed to start worker: {e}")

    # Worker_pid is set here (same value the worker writes) so the double-start
    # guard works immediately, before the worker's first status write.
    conn = _connect()
    try:
        _set_status(conn, worker_pid=pid)
    finally:
        conn.close()
    return {"started": True, "worker_pid": pid}


def action_reset(args):
    """Force-clear a stuck scan status. Escape hatch for the rare case where a
    worker was killed abnormally and its PID was later reused (so the liveness
    check wrongly reports it alive and blocks new scans)."""
    conn = _connect()
    try:
        if args.get("kind") == "images":
            _set_image_status(conn, running=False, phase="reset", worker_pid=None, error=None)
            return {"reset": True}
        if _meta_get(conn, "scan_status", {}).get("parked"):
            raise PdcError("Resume the saved confirmation instead of resetting it.")
        _set_status(conn, running=False, phase="reset", worker_pid=None, error=None)
        return {"reset": True}
    finally:
        conn.close()


def action_results(args):
    """Return detected groups, optionally filtered by level, paginated."""
    level = args.get("level")  # 'DUPLICATE' | 'PART' | 'CUT' | None
    limit = int(args.get("limit") or 100)
    offset = int(args.get("offset") or 0)
    conn = _connect()
    try:
        where, params = ("WHERE NOT EXISTS (SELECT 1 FROM ignored_media WHERE scene_id IN (scene_a,scene_b)) "
                         "AND NOT EXISTS (SELECT 1 FROM ignored_pairs "
                         "WHERE lo=min(scene_a,scene_b) AND hi=max(scene_a,scene_b))"), []
        if level:
            where += " AND level = ?"
            params.append(level)
        total = conn.execute(
            f"SELECT COUNT(*) FROM groups {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM groups {where} ORDER BY confidence DESC, group_id "
            f"LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        groups = []
        for r in rows:
            g = dict(r)
            try:
                g["runs"] = json.loads(g.pop("runs_json") or "[]")
            except (json.JSONDecodeError, TypeError):
                g["runs"] = []
            for side in ("scene_a", "scene_b"):
                meta = conn.execute(
                    "SELECT title, path, duration FROM scenes WHERE scene_id=?",
                    (g[side],),
                ).fetchone()
                g[side + "_meta"] = dict(meta) if meta else None
            groups.append(g)
        return {"total": total, "limit": limit, "offset": offset, "groups": groups}
    finally:
        conn.close()


def _decision(db, kind, a, b=None, fields=()):
    db.execute("INSERT INTO decisions(kind,a,b,fields,at) VALUES(?,?,?,?,?)",
               (kind, a, b, json.dumps(list(fields)), time.time()))


def action_media_list(args):
    """Persist scene exclusions independently of scan results and pair decisions."""
    db = _connect()
    try:
        op = args.get("kind", "list")
        if op != "list":
            ids = args.get("scene_ids")
            if op not in ("block", "restore") or not isinstance(ids, list) or not ids or any(
                    type(x) is not int or x <= 0 for x in ids):
                raise PdcError("Invalid media selection")
            with db:
                db.execute("BEGIN IMMEDIATE")
                st = _meta_get(db, "scan_status", {})
                if st.get("running") and not st.get("parked"):
                    raise PdcError("Wait for the scan to pause")
                for sid in dict.fromkeys(ids):
                    if op == "block":
                        row = db.execute("SELECT scene_id,title,path FROM scenes WHERE scene_id=?", (sid,)).fetchone()
                        if not row:
                            raise PdcError("Scene no longer indexed")
                        changed = db.execute("INSERT OR IGNORE INTO ignored_media VALUES(?,?,?,?)",
                                             (*row, time.time()))
                    else:
                        changed = db.execute("DELETE FROM ignored_media WHERE scene_id=?", (sid,))
                    if changed.rowcount:
                        _decision(db, "ignore_media" if op == "block" else "restore_media", sid)
        return {"items": [dict(r) for r in db.execute("SELECT * FROM ignored_media ORDER BY at DESC")]}
    finally:
        db.close()


def action_review(args):
    """Only explicit direct matches can be dismissed. Keep the underlying graph."""
    kind = args.get("kind")
    a, b = args.get("a"), args.get("b")
    if kind == "ignore_in_group":
        peers = args.get("peers")
        if (type(a) is not int or a <= 0 or not isinstance(peers, list) or not peers
                or any(type(x) is not int or x <= 0 or x == a for x in peers)
                or len(set(peers)) != len(peers)):
            raise PdcError("Invalid group selection")
    else:
        if type(a) is not int or type(b) is not int or min(a, b) <= 0 or a == b:
            raise PdcError("Expected two distinct scene IDs")
        lo, hi = sorted((a, b))
    db = _connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            st = _meta_get(db,"scan_status",{})
            if st.get("running") and not st.get("parked"):
                raise PdcError("Wait until the confirmation is paused")
            if kind == "ignore_in_group":
                # The UI must have confirmed exactly the currently visible neighbours.
                active = {r[0] for r in db.execute("""
                    SELECT CASE WHEN scene_a=? THEN scene_b ELSE scene_a END
                    FROM groups WHERE (scene_a=? OR scene_b=?)
                    AND NOT EXISTS (SELECT 1 FROM ignored_media WHERE scene_id IN (scene_a,scene_b))
                    AND NOT EXISTS (SELECT 1 FROM ignored_pairs
                                    WHERE lo=min(scene_a,scene_b) AND hi=max(scene_a,scene_b))
                """, (a, a, a))}
                if active != set(peers):
                    raise PdcError("Matches changed. Refresh the list and try again.")
                for peer in peers:
                    db.execute("INSERT INTO ignored_pairs VALUES(?,?)", sorted((a, peer)))
                    _decision(db, "ignore", a, peer)
                return {"changed": True, "count": len(peers)}
            if kind == "restore":
                changed = db.execute("DELETE FROM ignored_pairs WHERE lo=? AND hi=?", (lo, hi))
                if not changed.rowcount:
                    raise PdcError("Pair already restored")
            elif kind == "ignore":
                if not db.execute("SELECT 1 FROM groups WHERE (scene_a=? AND scene_b=?) "
                                  "OR (scene_a=? AND scene_b=?)", (a,b,b,a)).fetchone():
                    raise PdcError("Pair no longer present")
                changed = db.execute("INSERT OR IGNORE INTO ignored_pairs VALUES(?,?)", (lo, hi))
                if not changed.rowcount:
                    return {"changed": False}
            elif kind != "keep":
                raise PdcError("Unknown decision")
            _decision(db, kind, a, b)
        return {"changed": True}
    finally:
        db.close()


def action_history(args):
    db = _connect()
    try:
        before = int(args.get("before") or 0)
        rows = [dict(r) for r in db.execute(
            "SELECT * FROM decisions WHERE ?=0 OR id<? ORDER BY id DESC LIMIT 51", (before,before))]
        for row in rows:
            row["fields"] = json.loads(row["fields"])
        return {"events": rows[:50], "more": len(rows)>50,
                "ignored": [list(r) for r in db.execute("SELECT lo,hi FROM ignored_pairs ORDER BY lo,hi")]}
    finally:
        db.close()


def _merge_plan(args):
    import hashlib
    a, b = args.get("a"), args.get("b")
    if type(a) is not int or type(b) is not int or a == b or min(a,b) <= 0:
        raise PdcError("Invalid source or destination")
    if not _SERVER_CONNECTION:
        raise PdcError("Stash connection required")
    scenes = _still_there(_SERVER_CONNECTION, "scene", [a,b],
        "id title date details rating100 urls studio{id name} performers{id name} tags{id name}")
    if a not in scenes or b not in scenes:
        raise PdcError("Scene no longer available")
    src, dst = scenes[a], scenes[b]
    proposed, changes = {}, []
    def add(key, before, after, value):
        proposed[key] = value
        changes.append(dict(field=key, before=before, after=after))

    for key in ("title", "date", "details", "rating100"):
        val = src.get(key)
        if val not in (None, "") and val != dst.get(key):
            add(key, dst.get(key), val, val)
    old, new = dst.get("studio") or {}, src.get("studio") or {}
    if new.get("id") and old.get("id") != new["id"]:
        add("studio_id", old.get("name"), new.get("name") or new["id"], new["id"])
    for key, field in (("performers","performer_ids"), ("tags","tag_ids")):
        existing = {x["id"]:x["name"] for x in dst.get(key) or []}
        merged = {**existing, **{x["id"]:x["name"] for x in src.get(key) or []}}
        if merged.keys() != existing.keys():
            add(field, list(existing.values()), list(merged.values()), list(merged))
    old_urls = dst.get("urls") or []
    urls = list(dict.fromkeys(old_urls + (src.get("urls") or [])))
    if urls != old_urls:
        add("urls", old_urls, urls, urls)
    token = hashlib.sha256(json.dumps([a,b,scenes], sort_keys=True).encode()).hexdigest()
    return dict(a=a,b=b,token=token,changes=changes), proposed


def action_preview_merge(args):
    return _merge_plan(args)[0]


def action_merge(args):
    if PLUGIN_ID == "pdc_preview_016" or _guard_running():
        raise PdcError("Merge disabled during a scan or in the test sample")
    plan, proposed = _merge_plan(args)
    if args.get("token") != plan["token"]:
        raise PdcError("Metadata changed. Open a new preview.")
    fields = args.get("fields")
    if not isinstance(fields, list) or not fields or any(
            not isinstance(k,str) or k not in proposed for k in fields):
        raise PdcError("Select fields from the preview")
    update = {k: proposed[k] for k in fields}
    update["id"] = str(plan["b"])
    result = _gql_data(_SERVER_CONNECTION,
        "mutation($i:SceneUpdateInput!){sceneUpdate(input:$i){id}}", {"i":update})
    if str((result.get("sceneUpdate") or {}).get("id")) != update["id"]:
        raise PdcError("Stash did not confirm the update. Check the destination.")
    db = _connect()
    try:
        with db:
            if "title" in update:
                db.execute("UPDATE scenes SET title=? WHERE scene_id=?", (update["title"], plan["b"]))
            _decision(db, "merge", plan["a"], plan["b"], fields)
    finally:
        db.close()
    return {"updated":fields}


def action_clusters(args):
    """Return matches clustered under the largest video (parent) of each group."""
    conn = _connect()
    try:
        rows, gone = None, ()
        if args.get("preview"):
            data = _meta_get(conn, "preview", {})
            start = _meta_get(conn, "scan_status", {}).get("started_at")
            rows = data.get("rows", []) if data.get("start") == start else []
        elif _SERVER_CONNECTION and PLUGIN_ID != "pdc_preview_016":
            ids = {i for r in conn.execute("SELECT scene_a, scene_b FROM groups") for i in r}
            gone = ids - set(_still_there(_SERVER_CONNECTION, "scene", ids))
        clusters = _clusters(conn, rows, gone)
        return {"count": len(clusters), "clusters": clusters}
    finally:
        conn.close()


def _trash_mode(conn, args):
    enabled = (_meta_get(conn, "config", {}) or {}).get("temporary_trash", True) is not False
    if args.get("trash", True) is not enabled:
        raise PdcError("Trash setting changed. Refresh and review again.")
    return enabled


def _bin_dir():
    # Independent of the disposable scan tables. Never accept paths from the UI.
    from pathlib import Path
    folder = Path(_db_path() + ".trash")
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise PdcError("Unsafe trash folder")
    return folder


def _file_identity(path):
    import stat
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or path.resolve() != path:
        raise PdcError("Only regular files are supported")
    return [st.st_size, st.st_mtime_ns]


def _restore_payload(item, payload):
    from pathlib import Path
    target = Path(item["path"])
    if target.resolve() != target or os.path.lexists(target):
        raise PdcError("Original path unavailable or already occupied")
    if _file_identity(payload) != item["identity"]:
        raise PdcError("Trash file changed")
    # Exclusive creation. Never overwrite another file during recovery.
    if os.name == "nt":
        os.rename(payload, target)
    else:
        try:
            os.link(payload, target)
        except FileExistsError:
            raise
        except OSError:
            # Shares without hard links: keep the payload until a full exclusive
            # copy is durable. Never replace a file created by another process.
            import shutil
            with payload.open("rb") as src, target.open("xb") as out:
                shutil.copyfileobj(src, out, 1024*1024)
                out.flush()
                os.fsync(out.fileno())
            if target.stat().st_size != item["size"]:
                raise PdcError("Incomplete copy. Original remains in trash.")
            os.utime(target, ns=(payload.stat().st_atime_ns, item["identity"][1]))
        payload.unlink()


class Refused(PdcError):
    """A media left untouched, with the reason as a code for the page."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


_FILE = "path size fingerprints{type value}"
_FILES = {"scene": "files{%s}" % _FILE,
          "image": "visual_files{... on ImageFile{%s} ... on VideoFile{%s}}" % (_FILE, _FILE)}


def _files_of(kind, item):
    return (item or {}).get("files" if kind == "scene" else "visual_files") or []


def _kept_with(conn, kind, ids):
    """{id: the media matched with it, directly or not, that are not being removed}."""
    if kind == "scene":
        rows = conn.execute(
            "SELECT scene_a,scene_b FROM groups WHERE "
            "NOT EXISTS (SELECT 1 FROM ignored_media WHERE scene_id IN (scene_a,scene_b)) "
            "AND NOT EXISTS (SELECT 1 FROM ignored_pairs WHERE "
            "lo=min(scene_a,scene_b) AND hi=max(scene_a,scene_b))")
    else:
        rows = conn.execute("SELECT image_a,image_b FROM image_groups WHERE distance<=?",
                            (_get_config(conn)["image_dup_hamming"],))
    ids, out = set(ids), {}
    for group in _components([(r[0], r[1], None) for r in rows]):
        rest = set(group) - ids
        for i in ids.intersection(group):
            out[i] = rest
    return out


def _check_files(kind, files, kept):
    """A media with several files goes whole, and only if nothing unique goes with it."""
    from pathlib import Path
    if len(files) < 2:
        return
    def prints(f):
        return {x["type"]: x["value"] for x in f.get("fingerprints") or []
                if x["type"] in ("md5", "oshash")}
    first = prints(files[0])
    for f in files[1:]:
        other = prints(f)
        common = first.keys() & other.keys()
        if (not common or any(first[k] != other[k] for k in common)
                or int(f["size"]) != int(files[0]["size"])):
            raise Refused("different", "Its files are not identical")
    keepers = _still_there(_SERVER_CONNECTION, kind, kept, "id " + _FILES[kind]) if kept else {}
    held = [f for item in keepers.values() for f in _files_of(kind, item) if f.get("path")]
    if {f["path"] for f in files} & {f["path"] for f in held}:
        raise Refused("shared", "A file also belongs to the kept copy")
    def there(f):
        path = Path(f["path"])
        return path.is_file() and path.stat().st_size == int(f["size"])
    if not any(there(f) for f in held):
        raise Refused("no_copy", "No kept copy found on disk")


def _stage_media(kind, sid, expected=None, kept=()):
    """Move every file of a media to the trash, or none. One record for each file."""
    import uuid
    from pathlib import Path
    field = "findScene" if kind == "scene" else "findImage"
    data = _gql_data(_SERVER_CONNECTION,
        "query($id:ID!){configuration{general{stashes{path}}} "+field+"(id:$id){"+_FILES[kind]+"}}",
        {"id": str(sid)})
    files = _files_of(kind, data.get(field))
    if not files or not all(f.get("path") for f in files):
        raise Refused("no_file", "No file to move to the trash")
    if kind == "scene" and str(Path(files[0]["path"])) != expected:
        raise Refused("changed", "File changed. Refresh the index.")
    if any(parent.is_file() for f in files for parent in Path(f["path"]).parents):
        raise Refused("archive", "The file is inside an archive, which is never modified")
    _check_files(kind, files, kept)
    libraries = [Path(s["path"]).resolve() for s in data["configuration"]["general"]["stashes"]]
    at, group, staged = time.time(), uuid.uuid4().hex, []
    for f in files:
        src = Path(f["path"])
        if not src.is_absolute():
            raise Refused("changed", "File changed. Refresh the index.")
        if not os.path.lexists(src):
            raise Refused("missing", "File missing from the disk")
        identity = _file_identity(src)
        if int(f["size"]) != identity[0]:
            raise Refused("changed", "File size changed. Refresh Stash.")
        roots = [r for r in libraries if r in src.parents and r.stat().st_dev == src.stat().st_dev]
        if not roots or ".dupchecker-trash" in src.parts:
            raise PdcError("No safe trash location on this volume")
        folder = min(roots, key=lambda r:len(r.parts)) / ".dupchecker-trash"
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.resolve() != folder:
            raise PdcError("Unsafe trash path")
        key = uuid.uuid4().hex
        payload = folder / (key + ".pdc-trash")
        if os.path.lexists(payload):
            raise PdcError("Trash destination already exists")
        item = dict(key=key, path=str(src), stored=str(payload), identity=identity,
                    kind=kind, id=sid, at=at, size=identity[0])
        if len(files) > 1:
            item.update(group=group, parts=len(files))
        staged.append((item, _bin_dir() / (key + ".json"), payload))
    try:
        # Every record is on disk before the first file moves: a crash loses track of nothing.
        for item, record, _ in staged:
            with record.open("x") as f:
                json.dump(item, f)
                f.flush()
                os.fsync(f.fileno())
        for item, _, payload in staged:
            os.rename(item["path"], payload)
    except Exception:
        _restore_media(staged)
        raise
    return staged


def _restore_media(staged):
    """Put back every file of a media, or none, then forget their records."""
    from pathlib import Path
    away = []
    for item, _, payload in staged:
        target = Path(item["path"])
        if os.path.lexists(payload):
            if os.path.lexists(target):
                raise PdcError("Original path unavailable or already occupied")
            away.append((item, payload))
        elif not os.path.lexists(target) or _file_identity(target) != item["identity"]:
            raise PdcError("Trash file missing")
        # Else a crash left this file where it was: only its record goes.
    back = []
    try:
        for item, payload in away:
            _restore_payload(item, payload)
            back.append((item, payload))
    except Exception:
        for item, payload in back:
            os.rename(item["path"], payload)
        raise
    for _, record, _ in staged:
        record.unlink(missing_ok=True)


def _destroy_with_trash(kind, sid, expected, destroy, kept=()):
    staged = _stage_media(kind, sid, expected, kept)
    try:
        if any(_file_identity(payload) != item["identity"] for item, _, payload in staged):
            raise PdcError("Moved file could not be verified")
        destroy()
    except Exception:
        _restore_media(staged)
        raise
    # Only successfully detached files are eligible for permanent removal.
    for _, record, _ in staged:
        record.rename(record.with_suffix(".ready"))


def _failure(key, sid, exc):
    return {key: sid, "error": str(exc), "code": getattr(exc, "code", None)}


def _trash_snapshot():
    import hashlib
    from pathlib import Path
    entries = []
    for record in _bin_dir().iterdir():
        if record.suffix not in (".json", ".ready") or record.is_symlink():
            continue
        item = json.loads(record.read_text())
        payload = Path(item["stored"])
        if (record.stem != item["key"] or payload.name != record.stem+".pdc-trash"
                or payload.parent.name != ".dupchecker-trash"):
            raise PdcError("Invalid trash record")
        item["ready"] = record.suffix == ".ready" and _file_identity(payload) == item["identity"]
        entries.append((item, record, payload))
    entries.sort(key=lambda x:x[0]["at"], reverse=True)
    items = [x[0] for x in entries]
    token = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()
    return entries, {"items": items, "token": token}


def _retention_days(conn):
    value = _meta_get(conn, "trash_retention_days", 0)
    if type(value) is not int or not 0 <= value <= 3650:
        raise PdcError("Invalid trash retention setting")
    return value


def _trash_view(conn, snapshot):
    return dict(snapshot, retention_days=_retention_days(conn), server_time=time.time())


def action_trash(args):
    conn = _connect()
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            entries, snapshot = _trash_snapshot()
            op = args.get("kind", "list")
            if op == "list":
                return _trash_view(conn, snapshot)
            if op == "retention":
                days = args.get("days")
                if type(days) is not int or not 0 <= days <= 3650:
                    raise PdcError("Expected 0 to 3650 days")
                if args.get("token") != snapshot["token"] or args.get("previous") != _retention_days(conn):
                    raise PdcError("Trash or settings changed. Refresh first.")
                _meta_set(conn, "trash_retention_days", days)
                return _trash_view(conn, snapshot)
            if op not in ("restore","empty") or not entries or snapshot["token"] != args.get("token"):
                raise PdcError("Trash changed. Review its contents again.")
            state = _meta_get(conn,"scan_status",{})
            if state.get("running") and not state.get("parked"):
                raise PdcError("Wait for the scan to finish.")
            if op == "empty" and not all(item["ready"] for item,_,_ in entries):
                raise PdcError("Unconfirmed file in trash. Restore it first.")
            if op == "restore":
                # The files of one media come back together.
                picked = [x for x in entries if x[0]["key"] == args.get("key")]
                group = picked and picked[0][0].get("group")
                _restore_media([x for x in entries if x[0].get("group") == group] if group else picked)
            else:
                for item, record, payload in entries:
                    if _file_identity(payload) != item["identity"]:
                        raise PdcError("Trash file changed")
                    payload.unlink()
                    record.unlink()
            return _trash_view(conn, _trash_snapshot()[1])
    finally:
        conn.close()


def action_delete_scenes(args):
    """Serialize each explicit deletion with Resume, and require a positive response."""
    ids = args.get("scene_ids")
    if not isinstance(ids,list) or not ids or any(type(i) is not int or i<=0 for i in ids):
        raise PdcError("scene_ids (non-empty list of integers) required")
    if not _SERVER_CONNECTION or PLUGIN_ID == "pdc_preview_016":
        raise PdcError("Video deletion unavailable")
    delete_file = args.get("delete_file", True) is True
    deleted, failed, gone = [], [], []
    conn = _connect()
    try:
        kept = _kept_with(conn, "scene", ids)
        for sid in dict.fromkeys(ids):
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    st = _meta_get(conn,"scan_status",{})
                    if st.get("running") and not st.get("parked"):
                        raise PdcError("Wait for the confirmation to save its pause before deleting.")
                    if conn.execute("SELECT 1 FROM ignored_media WHERE scene_id=?", (sid,)).fetchone():
                        raise PdcError("Ignored media cannot be deleted")
                    found = _gql_data(_SERVER_CONNECTION, "query($id:ID!){findScene(id:$id){id %s}}" % _FILES["scene"],
                                      {"id": str(sid)}).get("findScene", {})
                    if found is None:
                        gone.append(sid)        # deleted from Stash since the scan: nothing left to do
                        continue
                    if st.get("parked"):
                        if st.get("full_scan") and not conn.execute("SELECT 1 FROM meta WHERE k='full_checkpoint'").fetchone():
                            raise PdcError("Missing full scan checkpoint")
                        if not st.get("full_scan") and not os.path.isfile(_db_path()+".reconfirm.sqlite"):
                            raise PdcError("Missing confirmation checkpoint")
                        if not conn.execute("SELECT 1 FROM groups WHERE (scene_a=? OR scene_b=?) "
                                "AND NOT EXISTS (SELECT 1 FROM ignored_media WHERE scene_id IN (scene_a,scene_b)) "
                                "AND NOT EXISTS (SELECT 1 FROM ignored_pairs WHERE "
                                "lo=min(scene_a,scene_b) AND hi=max(scene_a,scene_b))", (sid,sid)).fetchone():
                            raise PdcError("Scene is no longer in the review list")
                        indexed = conn.execute("SELECT path,file_hash FROM scenes WHERE scene_id=?", (sid,)).fetchone()
                        live = _gql_data(_SERVER_CONNECTION,
                            "query($id:ID!){findScene(id:$id){files{path duration fingerprints{type value}}}}",
                            {"id":str(sid)})
                        files = (live.get("findScene") or {}).get("files") or []
                        if not indexed or not files or files[0].get("path")!=indexed["path"]:
                            raise Refused("changed", "File changed. Refresh the index.")
                        f = files[0]
                        fp = {x["type"]:x["value"] for x in f.get("fingerprints") or []}
                        key = _file_hash(dict(f,oshash=fp.get("oshash"),phash=fp.get("phash")))
                        if not (indexed["file_hash"] or "").startswith(key+"|"):
                            raise Refused("changed", "File fingerprint changed. Refresh the index.")
                    trash = delete_file and _trash_mode(conn, args)

                    def destroy():
                        result = _gql_data(_SERVER_CONNECTION,
                            "mutation($i:SceneDestroyInput!){sceneDestroy(input:$i)}",
                            {"i":{"id":str(sid),"delete_file":delete_file and not trash,"delete_generated":True}})
                        if result.get("sceneDestroy") is not True:
                            raise PdcError("Stash did not confirm deletion")

                    if trash:
                        row = conn.execute("SELECT path FROM scenes WHERE scene_id=?", (sid,)).fetchone()
                        if not row:
                            raise PdcError("Scene no longer indexed")
                        _destroy_with_trash("scene", sid, row[0], destroy, kept.get(sid, ()))
                    else:
                        if delete_file:
                            _check_files("scene", _files_of("scene", found), kept.get(sid, ()))
                        destroy()
                    _decision(conn,"trash_file" if trash else "delete_file" if delete_file else "remove_scene",sid)
                    for table in ("scenes","segments","hash_bands"):
                        conn.execute(f"DELETE FROM {table} WHERE scene_id=?", (sid,))
                    conn.execute("DELETE FROM groups WHERE scene_a=? OR scene_b=?", (sid,sid))
                deleted.append(sid)
            except Exception as exc:
                failed.append(_failure("scene_id", sid, exc))
    finally:
        conn.close()
    return {"deleted":deleted,"failed":failed,"gone":gone}


def action_scan_images(args):
    """Start a (detached) image scan: native-phash near-dups + similar galleries."""
    conn = _connect()
    try:
        st = _image_status(conn)
        if _occupied(st):
            return {"started": False, "reason": "already running", "status": st}
        if not _SERVER_CONNECTION:
            raise PdcError("no server_connection (run inside Stash)")
        _set_image_status(conn, running=True, phase="img-starting",
                          error=None, started_at=time.time(), worker_pid=None)
    finally:
        conn.close()
    try:
        pid = _spawn_worker(_SERVER_CONNECTION, kind="images")
    except Exception as ex:
        conn = _connect()
        try:
            _set_image_status(conn, running=False, phase="error", error=f"spawn failed: {ex}")
        finally:
            conn.close()
        raise PdcError(f"failed to start image worker: {ex}")
    conn = _connect()
    try:
        _set_image_status(conn, worker_pid=pid)
        summary = _meta_get(conn, "image_summary", {})
    finally:
        conn.close()
    return {"started": True, "worker_pid": pid, "last_summary": summary}


def action_image_clusters(args):
    """Near-duplicate image groups (keep largest, flag the rest).

    Optional max_distance tightens the match at view time (0 = exact phash);
    defaults to the CURRENT image_dup_hamming so threshold changes apply
    without a re-scan.
    """
    md = args.get("max_distance")
    try:
        md = int(md) if md is not None else None
    except (TypeError, ValueError):
        md = None
    conn = _connect()
    try:
        if md is None:
            md = _get_config(conn).get("image_dup_hamming")
        clusters = _image_clusters(conn, _SERVER_CONNECTION, md)
        summary = _meta_get(conn, "image_summary", {}) or {}
        # The scan's own count goes stale as pairs are dealt with: say what is left,
        # and how many images Stash holds now next to how many were compared.
        summary["pairs_left"] = conn.execute("SELECT COUNT(*) FROM image_groups").fetchone()[0]
        if _SERVER_CONNECTION:
            summary["library"] = (_gql_data(
                _SERVER_CONNECTION, "{findImages(filter:{per_page:0}){count}}"
            ).get("findImages") or {}).get("count")
        return {"count": len(clusters), "clusters": clusters, "summary": summary,
                "max_distance": md}
    finally:
        conn.close()


def action_delete_images(args):
    """Delete the given images from Stash (optionally their files) + purge index."""
    ids = args.get("image_ids") or []
    if not isinstance(ids, list) or not ids:
        raise PdcError("image_ids (non-empty list) required")
    delete_file = bool(args.get("delete_file", True))
    if not _SERVER_CONNECTION:
        raise PdcError("no server_connection (run inside Stash)")
    sc = _SERVER_CONNECTION

    if any(type(x) is not int or x <= 0 for x in ids):
        raise PdcError("Invalid image IDs")
    def _destroy(batch, remove=delete_file):
        result = _gql_data(
            sc,
            "mutation($i:ImagesDestroyInput!){imagesDestroy(input:$i)}",
            {"i": {"ids": [str(x) for x in batch], "delete_file": remove,
                   "delete_generated": True}},
        )

        if result.get("imagesDestroy") is not True:
            raise PdcError("Stash did not confirm deletion")

    deleted, failed = [], []
    # Deleted from Stash since the scan: nothing left to do for these.
    there = _still_there(sc, "image", ids, "id " + _FILES["image"])
    gone = [x for x in dict.fromkeys(ids) if x not in there]
    ids = [x for x in ids if x in there]
    if delete_file:
        conn = _connect()
        try:
            kept = _kept_with(conn, "image", ids)
            if _trash_mode(conn, args):
                for sid in dict.fromkeys(ids):
                    try:
                        with conn:
                            conn.execute("BEGIN IMMEDIATE")
                            _trash_mode(conn, args)
                            _destroy_with_trash("image",sid,None,lambda: _destroy([sid],False), kept.get(sid, ()))
                        deleted.append(sid)
                    except Exception as exc:
                        failed.append(_failure("image_id", sid, exc))
                ids = []
            else:
                for sid in list(dict.fromkeys(ids)):
                    try:
                        _check_files("image", _files_of("image", there[sid]), kept.get(sid, ()))
                    except Exception as exc:
                        failed.append(_failure("image_id", sid, exc))
                        ids = [x for x in ids if x != sid]
        finally:
            conn.close()
    chunk = 100
    for i in range(0, len(ids), chunk):
        batch = ids[i:i + chunk]
        try:
            _destroy(batch)  # bulk delete (fast for "delete all duplicates")
            deleted.extend(int(x) for x in batch)
        except Exception:
            for x in batch:  # isolate which ids in the failed chunk are bad
                try:
                    _destroy([x])
                    deleted.append(int(x))
                except Exception as ex:
                    failed.append(_failure("image_id", x, ex))
    if deleted or gone:
        conn = _connect()
        try:
            _forget_images(conn, deleted + gone)
        finally:
            conn.close()
    _log(f"delete_images: deleted {len(deleted)}, failed {len(failed)}, files={delete_file}")
    return {"deleted": deleted, "failed": failed, "gone": gone, "delete_file": delete_file}


# --- opt-in write-back (never automatic; only on explicit user action) ------ #
_LEVEL_TAG = {
    "DUPLICATE": "PartialDup: Duplicate",
    "PART": "PartialDup: Part",
    "CUT": "PartialDup: Cut/Montage",
}


def _fmt_ts(s):
    s = int(max(0, round(s or 0)))
    return f"{s // 60}:{s % 60:02d}"


def _find_or_create_tag(sc, name):
    data = _gql_data(
        sc,
        "query($n:String!){findTags(tag_filter:{name:{value:$n,modifier:EQUALS}})"
        "{tags{id}}}",
        {"n": name},
    )
    tags = (data.get("findTags") or {}).get("tags") or []
    if tags:
        return tags[0]["id"]
    data = _gql_data(sc, "mutation($n:String!){tagCreate(input:{name:$n}){id}}", {"n": name})
    return (data.get("tagCreate") or {}).get("id")


def action_apply(args):
    """Opt-in: tag both scenes, add scene markers for matched ranges on the
    longer scene, and record the relationship in a custom field. Manual only."""
    gid = args.get("group_id")
    if gid is None:
        raise PdcError("missing group_id")
    if not _SERVER_CONNECTION:
        raise PdcError("no server_connection (run inside Stash)")
    sc = _SERVER_CONNECTION
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM groups WHERE group_id=?", (gid,)).fetchone()
        if not row:
            raise PdcError(f"group {gid} not found")
        level, a, b = row["level"], row["scene_a"], row["scene_b"]
        try:
            runs = json.loads(row["runs_json"] or "[]")
        except (json.JSONDecodeError, TypeError):
            runs = []

        tag_name = _LEVEL_TAG.get(level, "PartialDup")
        tag_id = _find_or_create_tag(sc, tag_name)
        # Additive tag on both scenes (bulk ADD never clobbers existing tags).
        _gql_data(
            sc,
            "mutation($ids:[ID!],$t:BulkUpdateIds){bulkSceneUpdate(input:"
            "{ids:$ids,tag_ids:$t}){id}}",
            {"ids": [str(a), str(b)], "t": {"mode": "ADD", "ids": [tag_id]}},
        )

        # Markers on the longer/containing scene at each matched range.
        markers, warnings = 0, []
        for r in runs[:25]:
            try:
                inp = {
                    "scene_id": str(a),
                    "seconds": float(r.get("a_start", 0)),
                    "title": f"{tag_name} ↔ scene {b} "
                             f"({_fmt_ts(r.get('b_start'))}-{_fmt_ts(r.get('b_end'))})",
                    "primary_tag_id": tag_id,
                }
                end = float(r.get("a_end", 0))
                if end > inp["seconds"]:
                    inp["end_seconds"] = end
                _gql_data(
                    sc,
                    "mutation($i:SceneMarkerCreateInput!){sceneMarkerCreate(input:$i){id}}",
                    {"i": inp},
                )
                markers += 1
            except PdcError as e:
                warnings.append(f"markers: {e}")
                break  # likely an unsupported field — stop trying

        # Relationship metadata on the shorter scene (best effort).
        try:
            payload = json.dumps({
                "level": level, "source_scene": a, "confidence": row["confidence"],
                "coverage_b": row["coverage_b"], "ranges": runs,
            })
            _gql_data(
                sc,
                "mutation($i:SceneUpdateInput!){sceneUpdate(input:$i){id}}",
                {"i": {"id": str(b), "custom_fields": {"partial": {"partial_dup": payload}}}},
            )
        except PdcError as e:
            warnings.append(f"custom_field: {e}")

        conn.execute("UPDATE groups SET applied=1 WHERE group_id=?", (gid,))
        conn.commit()
        return {"applied": True, "group_id": gid, "tag": tag_name,
                "markers": markers, "warnings": warnings}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Scene enumeration (GraphQL)
# --------------------------------------------------------------------------- #
def _enumerate_scenes(server_connection, scene_ids=None):
    """Page through findScenes, returning lightweight scene descriptors.

    Each: {id, title, path, duration, oshash, phash, sprite_url, vtt_url}.
    """
    query = """
    query($page:Int!) {
      findScenes(filter:{per_page:200, page:$page, sort:"id", direction:ASC}) {
        count
        scenes {
          id
          title
          files { path duration fingerprints { type value } }
          paths { sprite vtt }
        }
      }
    }
    """
    if scene_ids is not None:
        ids = sorted(set(map(int,scene_ids)))
        if not ids:
            return []
        if len(ids)>200:
            return [s for n in range(0,len(ids),200)
                    for s in _enumerate_scenes(server_connection,ids[n:n+200])]
        query = query.replace("findScenes(filter:", "findScenes(scene_ids:"+json.dumps(ids)+", filter:")
    base = _stash_base_url(server_connection)
    out = []
    page = 1
    while True:
        data = _gql_data(server_connection, query, {"page": page})
        block = (data or {}).get("findScenes") or {}
        if "count" not in block or "scenes" not in block:
            raise PdcError("Invalid scene list; previous results preserved")
        scenes = block.get("scenes") or []
        if not scenes:
            if len(out) < (block.get("count") or 0):
                raise PdcError("Incomplete scene list; previous results preserved")
            break
        for s in scenes:
            files = s.get("files") or []
            f0 = files[0] if files else {}
            fps = {fp.get("type"): fp.get("value") for fp in (f0.get("fingerprints") or [])}
            sprite = (s.get("paths") or {}).get("sprite")
            vtt = (s.get("paths") or {}).get("vtt")
            out.append({
                "id": int(s["id"]),
                "title": s.get("title") or "",
                "path": f0.get("path") or "",
                "duration": f0.get("duration") or 0.0,
                "oshash": fps.get("oshash"),
                "phash": fps.get("phash"),
                "sprite_url": _abs_url(base, sprite),
                "vtt_url": _abs_url(base, vtt),
            })
        if len(out) >= (block.get("count") or 0):
            break
        page += 1
    return out


def _abs_url(base, maybe_url):
    if not maybe_url:
        return None
    if maybe_url.startswith("http://") or maybe_url.startswith("https://"):
        return maybe_url
    return base + maybe_url if maybe_url.startswith("/") else f"{base}/{maybe_url}"


# --------------------------------------------------------------------------- #
# Worker loop  (Phase 1: enumerate; fingerprint/match added in later phases)
# --------------------------------------------------------------------------- #
def _worker_loop(server_connection, resume_full=False):
    _log(f"worker started pid={os.getpid()}")
    conn = _connect()
    saved = _meta_get(conn,"full_checkpoint") if resume_full else None
    try:
        if resume_full and not saved:
            raise PdcError("Full scan checkpoint missing")
        if saved and saved["plan"]:
            st = dict(saved["status"], started_at=time.time(), worker_pid=os.getpid(),
                      parked=False,paused=False,error=None,preview_revision=0)
            _meta_set(conn,"scan_status",st)
            groups = _resume_full(conn,server_connection,saved)
            _set_status(conn,running=False,phase="done",groups=groups,finished_at=time.time())
            _meta_set(conn,"full_checkpoint",None)
            return
        cfg = _get_config(conn)
        ffmpeg, _ = _ffmpeg_paths(cfg)
        # 'deep' mode deep-indexes everything; 'fast'/'hybrid' build the fast
        # (sprite) index and deep-confirm candidates later during matching.
        primary = "deep" if cfg.get("mode") == "deep" else "fast"

        _set_status(conn, running=True, phase="enumerating", worker_pid=os.getpid(),
                    scenes_done=0, errors=0, full_scan=True)
        scenes = _enumerate_scenes(server_connection)
        _set_status(conn, scenes_total=len(scenes), phase="indexing")
        _log(f"enumerated {len(scenes)} scenes; indexing pass={primary}")

        # Retry previous failures once per scan. Already successful deep
        # fingerprints are reused by _index_scene when the signature matches.
        active = set()
        failures = []
        if not scenes:
            raise PdcError("No scenes returned; previous results preserved")
        if len({s["id"] for s in scenes}) != len(scenes):
            raise PdcError("Scene list changed during enumeration; retry the scan")
        done = errors = total_segments = 0
        for s in scenes:
            sid = s["id"]
            if done % 5 == 0:
                _set_status(conn, current_scene=sid, failures=failures[:100])
            reason = None
            try:
                n = _index_scene(conn, s, primary, cfg, server_connection, ffmpeg)
            except Exception as ex:
                n, reason = 0, type(ex).__name__
            if not n and primary == "fast" and ffmpeg:
                _set_status(conn, current_scene=sid, phase="fallback")
                try:
                    n = _index_scene(conn, s, "deep", cfg, server_connection, ffmpeg)
                    reason = None
                except Exception as ex:
                    reason = ("file unavailable" if not os.path.isfile(s.get("path") or "")
                              else "decode: " + type(ex).__name__)
                _set_status(conn, phase="indexing")
            if n:
                total_segments += n
                active.add(sid)
            else:
                errors += 1
                failures.append({"id": sid, "reason": reason or "no usable frames"})
                _log(f"scene {sid} skipped: {failures[-1]['reason']}")
            done += 1
            if done % 5 == 0 or done == len(scenes):
                _set_status(conn, scenes_done=done, errors=errors,
                            segments=total_segments)
                _progress(0.70 * done / max(1, len(scenes)))  # indexing = first 70%
        _set_status(conn, failures=failures[:100], errors=errors)
        if not active or (len(scenes) > 1 and len(active) < 2):
            raise PdcError("Insufficient usable scenes; previous results preserved")

        _set_status(conn, scenes_done=done, errors=errors, segments=total_segments,
                    phase="matching")
        _log(f"indexed {done} scenes, {total_segments} segments, {errors} errors")

        _progress(0.72)
        groups = _match_and_classify(conn, cfg, server_connection, ffmpeg, active)
        _progress(1.0)

        _set_status(conn, running=False, phase="done", groups=groups,
                    finished_at=time.time())
        _plog("i", f"Partial dup scan complete: {groups} match group(s)")
    except FullPause:
        _park_full(conn,None)
    except ConfirmationParked:
        _plog("i","Scan paused and saved. Stash queue released.")
    except Exception as e:
        conn.rollback()
        if saved:
            _meta_set(conn,"scan_status",dict(saved["status"],error=str(e)))
            return
        _log(f"worker error: {type(e).__name__}: {e}")
        try:
            _set_status(conn, running=False, phase="error", error=str(e))
        except Exception:
            pass
    finally:
        conn.close()
    _log("worker finished")


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
def _guard_running():
    conn = _connect()
    try:
        st = _meta_get(conn, "scan_status", {}) or {}
        return bool(_occupied(st))
    finally:
        conn.close()


def action_task_scan(args):
    """Run the VIDEO scan IN-PROCESS as a Stash Task: drives the Tasks progress
    bar and fires Stash's job-completion notification. (Settings > Tasks uses
    this; the plugin's own page uses the detached-worker path.)"""
    if not _SERVER_CONNECTION:
        raise PdcError("no server_connection (run inside Stash)")
    if _guard_running():
        _plog("w", "a scan is already running; skipping")
        return {"skipped": True, "reason": "already running"}
    _plog("i", "Scanning library for partial video duplicates...")
    _worker_loop(_SERVER_CONNECTION)  # in-process; Stash tracks it as a Job
    conn = _connect()
    try:
        st = _meta_get(conn, "scan_status", {}) or {}
    finally:
        conn.close()
    if st.get("phase") == "error":
        raise PdcError(st.get("error") or "Scan failed")
    if st.get("parked"):
        return {"paused": True, "phase": st.get("phase")}
    return {"done": True, "groups": st.get("groups"), "phase": st.get("phase")}


def action_task_scan_images(args):
    """Run the IMAGE scan IN-PROCESS as a Stash Task (progress + notification)."""
    if not _SERVER_CONNECTION:
        raise PdcError("no server_connection (run inside Stash)")
    if _image_busy():
        _plog("w", "a scan is already running; skipping")
        return {"skipped": True, "reason": "already running"}
    _plog("i", "Scanning images for duplicates and similar clusters...")
    _worker_loop_images(_SERVER_CONNECTION)
    conn = _connect()
    try:
        summary = _meta_get(conn, "image_summary", {})
    finally:
        conn.close()
    return {"done": True, "summary": summary}


def action_transfer_metadata(args):
    """Copy scene metadata from a (partial) duplicate onto the kept scene, and
    optionally rename the kept scene's primary file after the source's.

    Overwrites title/details/date/rating/studio when the source has them;
    performers, tags and URLs are unioned. Opt-in, one explicit click per pair.
    """
    if not _SERVER_CONNECTION:
        raise PdcError("no server_connection (run inside Stash)")
    try:
        src_id = int(args.get("from_scene_id"))
        dst_id = int(args.get("to_scene_id"))
    except (TypeError, ValueError):
        raise PdcError("from_scene_id and to_scene_id must be integers")
    if src_id == dst_id:
        raise PdcError("source and destination are the same scene")
    rename = bool(args.get("rename", True))
    sc = _SERVER_CONNECTION

    scenes = _still_there(sc, "scene", [src_id, dst_id],
        "id title details date rating100 urls studio{id} performers{id} tags{id} "
        "files{id path basename parent_folder{id}}")
    src, dst = scenes.get(src_id), scenes.get(dst_id)
    if not src or not dst:
        raise PdcError("scene not found (source or destination)")

    upd = {"id": str(dst_id)}
    for k in ("title", "details", "date"):
        if src.get(k):
            upd[k] = src[k]
    if src.get("rating100") is not None:
        upd["rating100"] = src["rating100"]
    if (src.get("studio") or {}).get("id"):
        upd["studio_id"] = src["studio"]["id"]
    urls = list(dict.fromkeys((dst.get("urls") or []) + (src.get("urls") or [])))
    if urls:
        upd["urls"] = urls
    perf = list(dict.fromkeys(
        [p["id"] for p in (dst.get("performers") or [])]
        + [p["id"] for p in (src.get("performers") or [])]))
    if perf:
        upd["performer_ids"] = perf
    tags = list(dict.fromkeys(
        [t["id"] for t in (dst.get("tags") or [])]
        + [t["id"] for t in (src.get("tags") or [])]))
    if tags:
        upd["tag_ids"] = tags
    _gql_data(sc, "mutation($i:SceneUpdateInput!){sceneUpdate(input:$i){id}}", {"i": upd})

    renamed, new_basename, warning = False, None, None
    if rename:
        sfile = (src.get("files") or [{}])[0]
        dfile = (dst.get("files") or [{}])[0]
        if sfile.get("basename") and dfile.get("basename") and dfile.get("id"):
            s_stem = os.path.splitext(sfile["basename"])[0]
            d_ext = os.path.splitext(dfile["basename"])[1]
            new_basename = s_stem + d_ext
            dfolder = (dfile.get("parent_folder") or {}).get("id")
            if not dfolder:
                warning = "metadata copied, but rename failed: destination folder unknown"
                new_basename = None
            elif new_basename != dfile["basename"]:
                try:
                    # moveFiles requires a destination folder even for a same-folder
                    # rename ("must specify destination folder or path") - pass the
                    # file's current parent folder back so it only renames in place.
                    _gql_data(sc, "mutation($i:MoveFilesInput!){moveFiles(input:$i)}",
                              {"i": {"ids": [str(dfile["id"])],
                                     "destination_folder_id": dfolder,
                                     "destination_basename": new_basename}})
                    renamed = True
                except Exception as ex:
                    warning = f"metadata copied, but rename failed: {ex}"
                    new_basename = None
            else:
                new_basename = None  # already named like the source
        else:
            warning = "metadata copied, but file info missing - rename skipped"

    # Best-effort: keep the plugin's own index display fields in sync so the
    # clusters list shows the new title/name without a re-scan.
    conn = _connect()
    try:
        with conn:
            if upd.get("title"):
                conn.execute("UPDATE scenes SET title=? WHERE scene_id=?",
                             (upd["title"], dst_id))
            if renamed and new_basename:
                row = conn.execute("SELECT path FROM scenes WHERE scene_id=?",
                                   (dst_id,)).fetchone()
                if row and row["path"]:
                    sep = "/" if "/" in row["path"] else "\\"
                    parent = row["path"].rsplit(sep, 1)[0]
                    conn.execute("UPDATE scenes SET path=? WHERE scene_id=?",
                                 (parent + sep + new_basename, dst_id))
    finally:
        conn.close()

    _log(f"transfer_metadata: scene {src_id} -> {dst_id}, renamed={renamed}"
         + (f" ({warning})" if warning else ""))
    return {"transferred": True, "from": src_id, "to": dst_id,
            "renamed": renamed, "new_basename": new_basename, "warning": warning}


ACTIONS = {
    "trash": action_trash,
    "check": action_check,
    "task_scan": action_task_scan,
    "task_scan_images": action_task_scan_images,
    "get_config": action_get_config,
    "set_config": action_set_config,
    "reset_config": action_reset_config,
    "scan": action_scan,
    "pause_video": action_pause,
    "reconfirm": action_reconfirm,
    "scan_status": action_scan_status,
    "retry_failed": action_retry_failed,
    "results": action_results,
    "media_list": action_media_list,
    "review": action_review,
    "history": action_history,
    "preview_merge": action_preview_merge,
    "merge": action_merge,
    "clusters": action_clusters,
    "delete_scenes": action_delete_scenes,
    "transfer_metadata": action_transfer_metadata,
    "scan_images": action_scan_images,
    "image_clusters": action_image_clusters,
    "delete_images": action_delete_images,
    "apply": action_apply,
    "reset": action_reset,
}


def main():
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
    except Exception:
        raw = sys.stdin.read()
    if not raw.strip():
        _write(None, "empty stdin")
        return

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        _write(None, f"invalid JSON: {e}")
        return

    args = payload.get("args") if isinstance(payload, dict) and "args" in payload else payload
    if not isinstance(args, dict):
        _write(None, "args must be an object")
        return

    global _SERVER_CONNECTION
    if isinstance(payload, dict) and isinstance(payload.get("server_connection"), dict):
        _SERVER_CONNECTION = payload["server_connection"]

    action = args.get("action")
    if not action:
        _write(None, "missing 'action'")
        return

    # Detached worker is not a request/response action — it runs the pipeline and
    # writes progress to the DB until done.
    if PLUGIN_ID == "pdc_preview_016":
        internal = (action == "__worker" and "args" not in payload and
                    args.get("kind") in ("reconfirm", "resume"))
        if not internal and action not in {"review", "history", "preview_merge", "check", "clusters", "results", "get_config",
                                           "scan_status", "image_clusters", "pause_video", "reconfirm"}:
            _write(None, "Disabled in test sample")
            return
    if action == "__worker":
        if args.get("kind") in ("reconfirm", "resume"):
            sys.modules["partialdup"] = sys.modules[__name__]
            _recheck(_SERVER_CONNECTION, args["kind"] == "resume")
        elif args.get("kind") == "retry":
            sys.modules["partialdup"] = sys.modules[__name__]
            import reconfirm
            reconfirm.retry(_SERVER_CONNECTION)
        elif args.get("kind") == "resume_full":
            _worker_loop(_SERVER_CONNECTION, resume_full=True)
        elif args.get("kind") == "images":
            _worker_loop_images(_SERVER_CONNECTION)
        else:
            _worker_loop(_SERVER_CONNECTION)
        sys.exit(0)

    handler = ACTIONS.get(action)
    if not handler:
        _write(None, f"unknown action '{action}'. valid: {sorted(ACTIONS)}")
        return

    try:
        result = handler(args)
        _write(result, None)
    except PdcError as e:
        _write(None, str(e))
    except Exception as e:
        _write(None, f"unhandled error: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
