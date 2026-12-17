"use strict";
// Partial Duplicate Checker - Stash UI plugin.
//
// Complements Stash's built-in (whole-file phash) duplicate checker. Two modes:
//   Videos - cuts/parts/montages, clustered under the longest video.
//   Images - near-duplicates (keep one) using Stash's native image phash, plus
//            auto-collecting similar images into galleries.
// Never changes the library unless you delete (opt-in).
(function () {
  const api = window.PluginApi;
  if (!api) {
    console.error("[partialdup] PluginApi not available");
    return;
  }
  const React = api.React;
  const e = React.createElement;
  const { Button, Badge, Spinner, Form } = api.libraries.Bootstrap;
  const { gql, useApolloClient } = api.libraries.Apollo;
  const { Icon } = api.components;
  const FA = api.libraries.FontAwesomeSolid;

  const PLUGIN_ID = "partial_dup_checker";
  const sampleMode = PLUGIN_ID === "pdc_preview_016";
  const ROUTE = sampleMode ? "/partial-duplicates-preview" : "/partial-duplicates";
  const NATIVE_ROUTE = "/sceneDuplicateChecker";
  const LOG = "[partialdup]";

  const LEVELS = {
    DUPLICATE: { label: "Duplicate", variant: "danger" },
    PART: { label: "Part", variant: "warning" },
    CUT: { label: "Cut/Montage", variant: "info" },
  };

  const HELP = [
    { t: "Overview", c: [
      ["p", "Finds duplicates Stash's built-in checker can't see. Videos: clips, cuts " +
        "and montages taken from videos you already have. Images: near-duplicates (crops/" +
        "resizes/re-encodes) plus visually-similar groups. It never changes your library " +
        "unless you delete something."],
    ]},
    { t: "Quick start", c: [
      ["ol", [
        "Pick Videos or Images at the top.",
        "Click Scan - it runs as a Stash Task in the background (also startable from " +
          "Settings > Tasks), so it shows up in Stash's own Job Queue and survives " +
          "closing this tab. Cancel scan here (or Stop from the Job Queue) stops it.",
        "Each box is one item to KEEP (by default the longest video / largest image) " +
          "with the duplicates below.",
        "Videos: pick a keep mode - Longest, Best quality (resolution then bitrate), " +
          "Newest or Oldest (scene's created date) protect one keeper per group " +
          "automatically. Manual protects nothing: every file, the longest included, " +
          "gets a checkbox.",
        "In an auto mode, the green Keep button on any row overrides the rule for " +
          "that group; Select all duplicates ticks every non-kept file of every group.",
        "Merge previews metadata from a video before you choose fields to apply to the kept copy. Files retain their names.",
        "Ignore a match hides a direct match across rescans. History restores ignored pairs.",
        "Tick the ones to remove, click Delete, and confirm.",
        "Groups load 25 at a time (Load more / Show all at the bottom) - a big " +
          "library can return thousands of groups, and rendering them all at once " +
          "would make the page sluggish.",
      ]],
    ]},
    { t: "Levels (videos)", c: [
      ["dl", [
        ["Duplicate", "Same content end to end (re-encode/recrop)."],
        ["Part", "A contiguous chunk of the longer video."],
        ["Cut / Montage", "A partial, reordered or spliced overlap."],
      ]],
    ]},
    { t: "Images", c: [
      ["p", "Near-duplicate images are grouped keep-one. Like videos, pick a keep " +
        "mode: Largest (default), Newest, Oldest (created date) or Manual (free " +
        "selection, every tile ticks). The Match filter narrows groups instantly, no " +
        "re-scan: Exact = identical phash only (a red 'exact' badge marks those " +
        "tiles), Strict = near-identical (distance <= 2, e.g. the same image " +
        "re-saved or resized), Normal = up to the configured duplicate threshold. " +
        "Tightening the threshold in Settings > Plugins also applies instantly; " +
        "loosening it beyond what the last scan stored needs a re-scan."],
      ["p", "Galleries: the 'Group similar images into galleries' switch controls " +
        "whether the next scan actually creates Stash galleries from visually-similar " +
        "(non-identical) images, or only reports what it would create (OFF, the " +
        "default). Similar-image grouping is separate from duplicate detection."],
    ]},
    { t: "Deleting", c: [
      ["p", "In the auto keep modes the KEEP item is never selectable, so you can't " +
        "delete the copy you're keeping (use the Keep button to change which copy that " +
        "is). In MANUAL mode nothing is protected - whatever you tick gets deleted. " +
        "By default files are moved to Trash until you empty it. Restoring a file does not recover Stash metadata. " +
        "When temporary trash is off, deleting files is permanent."],
    ]},
    { t: "Settings - where", c: [
      ["p", "Two places, split by purpose. The Settings button here (toolbar) holds the " +
        "video-scan tunables; changes apply to the NEXT scan and Reset defaults restores " +
        "everything. Stash's Settings > Plugins page holds the FFmpeg paths and the " +
        "image/gallery thresholds - a value set there wins over the panel - plus the " +
        "server-wide 'Top bar access' choice (both/menu/icon); the Navbar option in the " +
        "panel here can override it per browser. Gallery dry-run/skip toggles act " +
        "immediately from the Images toolbar."],
    ]},
    { t: "Settings - video scan", c: [
      ["dl", [
        ["Scan mode", "Hybrid uses Stash's existing sprite thumbnails to shortlist " +
          "candidate pairs, then ffmpeg-decodes just those for precise ranges - best " +
          "speed/accuracy. Fast is sprites only (~30s granularity): quick, finds whole " +
          "duplicates, misses short cuts. Deep decodes every scene: most accurate, slowest."],
        ["Deep sampling interval", "Seconds between sampled frames in deep/hybrid " +
          "confirmation. Lower = finds shorter clips and tighter ranges, but scans slower. " +
          "Default 2s; a 6s clip needs ~3 samples to register."],
        ["Min match length", "Matches whose longest shared run is shorter than this are " +
          "rejected (unless the clip is near-fully covered). Raise it if you get " +
          "coincidental matches between similar-looking scenes; lower it to catch very " +
          "short clips. Default 6s."],
        ["Segment similarity (hamming)", "How different two sampled frames may be and " +
          "still count as the same (0-16 bits). Lower = stricter: fewer false matches, " +
          "but re-encodes/watermarks may escape. Default 7."],
      ]],
    ]},
    { t: "Settings - match thresholds", c: [
      ["dl", [
        ["Duplicate: min coverage", "Both videos must match over at least this fraction " +
          "of their length (both ways) to be called DUPLICATE. Default 0.95."],
        ["Part: min contiguous coverage", "The shorter video must be one continuous " +
          "chunk of the longer covering at least this fraction of it. Default 0.90."],
        ["Cut/Montage: min total coverage", "Total (possibly reordered) overlap of the " +
          "shorter video to be flagged CUT. Lowering finds looser montages but risks " +
          "false positives. Default 0.60."],
      ]],
    ]},
    { t: "Settings - performance", c: [
      ["dl", [
        ["Min shared segments / top-K / max pairs", "Bound how many candidate pairs the " +
          "matcher considers on big libraries. Raise to be more exhaustive, lower to " +
          "speed up huge collections."],
        ["Hybrid deep budgets", "Caps on how many scenes/pairs get the expensive ffmpeg " +
          "confirmation, plus a wall-clock budget so a scan always finishes. Matches " +
          "beyond the budget simply stay at sprite precision."],
      ]],
    ]},
    { t: "Settings - Stash plugin page (FFmpeg + Images)", c: [
      ["dl", [
        ["Top bar access", "'both' shows the menu entry AND the right-side shortcut " +
          "icon, 'menu' only the menu entry, 'icon' only the shortcut. Server-wide " +
          "default for every browser; reload after changing."],
        ["ffmpeg / ffprobe path", "Leave empty to use PATH (or PDC_FFMPEG/PDC_FFPROBE " +
          "env). Set a full path if Stash's container/host has them elsewhere."],
        ["Per-video decode timeout", "Kills a decode stuck on a corrupt file. Default 600s."],
        ["Images: duplicate threshold", "Phash distance <= this = duplicate (keep one). " +
          "Lower = stricter. Default 4."],
        ["Images: similar threshold", "Between duplicate and this = visually similar - " +
          "grouped into gallery clusters instead. Default 10."],
        ["Images: min cluster size", "Similar groups smaller than this are ignored. Default 3."],
        ["Galleries: prefix / max per scan", "Title prefix for auto-created galleries, " +
          "and a per-scan creation cap. Default 'Similar images' / 200."],
      ]],
    ]},
    { t: "FAQ", c: [
      ["dl", [
        ["Does it change my library?", "No. Scanning only reads. Deletes happen only when you click them."],
        ["Where do I run it?", "This page, or Settings > Tasks > Plugin Tasks - either way it's the same " +
          "Stash Task, tracked in Stash's Job Queue with a progress bar and completion notification."],
        ["Can I cancel a scan?", "Yes - the Cancel scan button here, or Stop on the job from Stash's own " +
          "Job Queue (bell icon). Work already indexed is kept; re-scanning later resumes from there."],
      ]],
    ]},
  ];

  const renderHelp = () => HELP.map((s, i) =>
    e("section", { key: i, className: "pdc-help-sec" },
      e("h4", null, s.t),
      s.c.map((blk, j) => {
        const [kind, val] = blk;
        if (kind === "p") return e("p", { key: j }, val);
        if (kind === "ul") return e("ul", { key: j }, val.map((x, k) => e("li", { key: k }, x)));
        if (kind === "ol") return e("ol", { key: j }, val.map((x, k) => e("li", { key: k }, x)));
        if (kind === "dl") return e("dl", { key: j }, val.flatMap((pr, k) =>
          [e("dt", { key: "t" + k }, pr[0]), e("dd", { key: "d" + k }, pr[1])]));
        return null;
      })));

  const RUN_OPERATION = gql`
    mutation PartialDup_Run($id: ID!, $args: Map!) {
      runPluginOperation(plugin_id: $id, args: $args)
    }
  `;
  // Start a scan as a native Stash Task (see the yml `tasks:` block) instead
  // of a plugin-private operation, so Stash tracks it in its own Job Queue -
  // visible, cancellable (stopJob), with its own completion notification.
  const RUN_TASK = gql`
    mutation PartialDup_RunTask($id: ID!, $name: String!) {
      runPluginTask(plugin_id: $id, task_name: $name)
    }
  `;
  const STOP_JOB = gql`
    mutation PartialDup_StopJob($jobId: ID!) {
      stopJob(job_id: $jobId)
    }
  `;
  // Fallback lookup to recover a running job's id after a page reload (the
  // id returned by runPluginTask isn't persisted anywhere else).
  const JOB_QUEUE = gql`
    query PartialDup_JobQueue {
      jobQueue { id status description }
    }
  `;
  // Must match the `name:` of the corresponding task in partial_dup_checker.yml
  // exactly - Stash looks the task up by that string.
  const TASK_NAME = {
    video: "Scan videos for partial duplicates",
    image: "Scan images for duplicates and similar galleries",
  };
  // Scene info for the keep modes: created_at (date added to Stash; file
  // mod_time only as fallback) for Newest/Oldest, and resolution/bitrate for
  // Best quality. Fetched live from Stash so no plugin re-scan is needed.
  const REMOVAL_INFO = gql`
    query PartialDup_RemovalInfo($ids:[Int!]) {
      findScenes(scene_ids:$ids){scenes{id title details date rating100 urls studio{id} tags{id} performers{id}}}
    }
  `;
  const SCENE_DATES = gql`
    query PartialDup_SceneInfo($ids: [Int!]) {
      findScenes(scene_ids: $ids) {
        scenes { id created_at files { id mod_time width height bit_rate size } }
      }
    }
  `;

  const KEEP_MODES = [
    { key: "LONGEST", label: "Longest" },
    { key: "BEST", label: "Best quality" },
    { key: "NEWEST", label: "Newest" },
    { key: "OLDEST", label: "Oldest" },
    { key: "MANUAL", label: "Manual" },
  ];
  // Quality ranking: resolution first, bitrate as tiebreak, then file size.
  const qScore = (q) => q ? (q.w || 0) * (q.h || 0) * 1e7 + (q.br || 0) + (q.size || 0) / 1e6 : -1;
  const qLabel = (q) => q && q.w && q.h ? `${q.w}x${q.h}` : "";

  const IKEEP_MODES = [
    { key: "LARGEST", label: "Largest" },
    { key: "NEWEST", label: "Newest" },
    { key: "OLDEST", label: "Oldest" },
    { key: "MANUAL", label: "Manual" },
  ];
  // View-time match filter over the stored pairs (phash hamming distance).
  const IMATCH_MODES = [
    { key: "normal", label: "Normal", md: null },   // current image_dup_hamming
    { key: "strict", label: "Strict", md: 2 },
    { key: "exact", label: "Exact", md: 0 },
  ];

  // Groups render in batches instead of all at once - a scan on a big library
  // can return thousands of clusters, and mounting every card up front makes
  // the page sluggish (and can look like the scan silently stalled/skipped
  // most of the library, when it's really just the render that's slow).
  const CLUSTERS_PAGE_SIZE = 25;

  // Backend tunables exposed in the Settings panel. Keys must exist in the
  // plugin's DEFAULT_CONFIG (set_config rejects unknown keys).
  const CFG_FIELDS = [
    { g: "Video scan", k: "mode", label: "Scan mode", type: "select", opts: [
        ["hybrid", "Hybrid - sprites shortlist, ffmpeg confirms (recommended)"],
        ["fast", "Fast - sprite thumbnails only (~30s granularity)"],
        ["deep", "Deep - ffmpeg-decode every scene (slow, most accurate)"]] },
    { g: "Video scan", k: "deep_interval_s", label: "Deep sampling interval (s)", type: "number", min: 0.5, max: 30, step: 0.5,
      help: "ffmpeg sampling cadence; lower = finer matches, slower scan" },
    { g: "Video scan", k: "min_match_seconds", label: "Min match length (s)", type: "number", min: 0, max: 300, step: 1,
      help: "reject matches whose longest shared run is shorter than this" },
    { g: "Video scan", k: "segment_hamming", label: "Segment similarity (hamming 0-16)", type: "int", min: 0, max: 16,
      help: "lower = stricter frame matching, fewer coincidences" },
    { g: "Match thresholds (0-1)", k: "dup_min_coverage", label: "Duplicate: min coverage", type: "number", min: 0, max: 1, step: 0.01 },
    { g: "Match thresholds (0-1)", k: "part_min_coverage", label: "Part: min contiguous coverage", type: "number", min: 0, max: 1, step: 0.01 },
    { g: "Match thresholds (0-1)", k: "cut_min_coverage", label: "Cut/Montage: min total coverage", type: "number", min: 0, max: 1, step: 0.01 },
    { g: "Performance limits", k: "min_candidate_segs", label: "Min shared segments to shortlist", type: "int", min: 1, max: 100 },
    { g: "Performance limits", k: "top_k_candidates", label: "Candidates per scene (top-K)", type: "int", min: 1, max: 1000 },
    { g: "Performance limits", k: "max_candidate_pairs", label: "Max candidate pairs", type: "int", min: 100, max: 10000000 },
    { g: "Performance limits", k: "max_deep_scenes", label: "Hybrid: max deep scenes", type: "int", min: 1, max: 100000 },
    { g: "Performance limits", k: "max_deep_pairs", label: "Hybrid: max deep pairs", type: "int", min: 1, max: 1000000 },
    { g: "Performance limits", k: "max_deep_seconds", label: "Hybrid: deep time budget (s, 0 = unlimited)", type: "int", min: 0, max: 86400 },
  ];

  // Navbar display preference. Resolution order: per-browser localStorage
  // override > server-wide `nav_display` plugin setting (Settings > Plugins)
  // > "both". Read on every navbar render so a change applies on the next
  // navigation/reload.
  const NAV_PREF_KEY = "pdc_nav_display";
  const NAV_PREFS = [
    ["both", "Menu entry + right-side icon"],
    ["menu", "Menu entry only (icon + name)"],
    ["icon", "Right-side icon only"],
  ];
  const isNavPref = (v) => NAV_PREFS.some((p) => p[0] === v);
  let navPrefServer = null;
  try {
    window.fetch("/graphql", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: "{ configuration { plugins } }" }),
    }).then((r) => r.json()).then((j) => {
      const p = j && j.data && j.data.configuration && j.data.configuration.plugins;
      const v = p && p[PLUGIN_ID] && p[PLUGIN_ID].nav_display;
      if (typeof v === "string" && isNavPref(v.trim().toLowerCase()))
        navPrefServer = v.trim().toLowerCase();
    }).catch(() => { /* not critical */ });
  } catch (ex) { /* not critical */ }
  const getNavPrefLocal = () => {
    try { return window.localStorage.getItem(NAV_PREF_KEY) || ""; } catch (ex) { return ""; }
  };
  const getNavPref = () => {
    const local = getNavPrefLocal();
    if (isNavPref(local)) return local;
    return navPrefServer || "both";
  };
  const setNavPrefStored = (v) => {
    try {
      if (v) window.localStorage.setItem(NAV_PREF_KEY, v);
      else window.localStorage.removeItem(NAV_PREF_KEY);
    } catch (ex) { /* private mode */ }
  };

  const navigateTo = (path) => {
    if (api.utils && typeof api.utils.navigate === "function") api.utils.navigate(path);
    else window.location.assign(path);
  };
  const fmtTime = (s) => {
    s = Math.max(0, Math.round(s || 0));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
  };
  const basename = (p) => (p || "").replace(/\\/g, "/").split("/").pop();
  const fmtDate = (ms) => ms ? new Date(ms).toLocaleDateString() : "";

  const sThumb = (id, meta) =>
    e("a", { href: `/scenes/${id}`, target: "_blank", rel: "noreferrer" },
      e("img", { className: "pdc-thumb-sm", loading: "lazy", src: `/scene/${id}/screenshot`,
        alt: (meta && meta.title) || `Scene ${id}` }));
  const iThumb = (id, meta) =>
    e("a", { href: `/images/${id}`, target: "_blank", rel: "noreferrer" },
      e("img", { className: "pdc-thumb-sm", loading: "lazy", src: `/image/${id}/thumbnail`,
        alt: (meta && meta.title) || `Image ${id}` }));
  const sLink = (id, meta) =>
    e("a", { href: `/scenes/${id}`, target: "_blank", rel: "noreferrer", className: "pdc-title",
      title: (meta && (meta.title || meta.path)) || `Scene ${id}` },
      (meta && (meta.title || basename(meta.path))) || `Scene ${id}`);
  const iLink = (id, meta) =>
    e("a", { href: `/images/${id}`, target: "_blank", rel: "noreferrer", className: "pdc-title",
      title: (meta && meta.title) || `Image ${id}` },
      (meta && meta.title) || `Image ${id}`);

  // ---- video cluster card ------------------------------------------------- //
  // Auto modes (Longest/Newest/Oldest): the keeper sits in the header, cannot
  // be selected, and each row has a Keep override button. Manual mode: NO
  // protected keeper - every file (the longest included) is a selectable row.
  const bytes = n => n >= 1073741824 ? (n / 1073741824).toFixed(2) + " GiB" : (n / 1048576).toFixed(1) + " MiB";
  function fileTotals(ids, quality) {
    const files = new Map();
    let missing = 0;
    for (const id of new Set(ids)) {
      const q = quality[id];
      if (!q || !q.files.length) { missing++; continue; }
      for (const file of q.files) {
        if (!file.id || !(Number(file.size) > 0)) { missing++; continue; }
        files.set(file.id, Number(file.size));
      }
    }
    const total = [...files.values()].reduce((a, b) => a + b, 0);
    return {total,missing,count:files.size};
  }
  function estimate(ids,quality) {
    const {total,missing,count}=fileTotals(ids,quality);
    return (count ? "≈ " + bytes(total) : "Size unknown") + (missing ? " · incomplete" : "");
  }

  const defaultFilters = {confidence:"",minutes:"",maxMinutes:"",size:"",maxSize:"",resolution:"",sort:"default"};
  const membersOf = c => [c.parent,...c.members];
  function filterGroups(source, tab, f, quality, keeperOf) {
    const ok = item => {
      const q=quality[item.scene_id], seconds=item.meta?.duration;
      const size=fileTotals([item.scene_id],quality);
      if (f.minutes && !(seconds >= 60*f.minutes)) return false;
      if (f.maxMinutes && !(seconds > 0 && seconds <= 60*f.maxMinutes)) return false;
      if ((f.size || f.maxSize) && size.missing) return false;
      if (f.size && size.total < f.size*1073741824) return false;
      if (f.maxSize && size.total > f.maxSize*1073741824) return false;
      return !f.resolution || (q && Math.min(q.w,q.h)>=Number(f.resolution));
    };
    const filtered=source.filter(c=>{
      const ids=new Set(membersOf(c).filter(ok).map(i=>i.scene_id));
      return c.edges.some(edge=>(tab==="ALL"||edge.level===tab) &&
        (!f.confidence || edge.confidence*100 >= f.confidence) && (ids.has(edge.a)||ids.has(edge.b)));
    });
    if (f.sort==="default") return filtered;
    const scores=new Map(filtered.map(c=>{
      const keep=keeperOf(c);
      const {missing,total}=fileTotals(membersOf(c).map(i=>i.scene_id).filter(id=>id!==keep),quality);
      return [c,missing || keep==null ? null:total];
    }));
    return filtered.sort((a,b)=>{
      const x=scores.get(a),y=scores.get(b);
      return x==null||y==null ? Number(x==null)-Number(y==null) : (x-y)*(f.sort==="desc"?-1:1);
    });
  }

  function ReviewFilters({filters,update,total,count,manual}) {
    const field=(key,label,max,step=1)=>e("label",{key},label,
      e("input",{type:"number",min:0,max,step,value:filters[key],placeholder:"Any",
        onChange:ev=>update({...filters,[key]:ev.target.value===""?"":String(Math.min(max,Math.max(0,Number(ev.target.value))))})}));
    return e("section",{className:"pdc-filters"},
      field("confidence","Min match %",100,1),field("minutes","Min minutes",999999,.1),field("maxMinutes","Max minutes",999999,.1),
      field("size","Min GiB",999999,.01),field("maxSize","Max GiB",999999,.01),
      e("label",null,"Min resolution",e("select",{value:filters.resolution,onChange:ev=>update({...filters,resolution:ev.target.value})},
        e("option",{value:""},"Any"),[480,720,1080,1440,2160,4320].map(n=>e("option",{key:n,value:n},n+"p")))),
      e("label",null,"Savings",e("select",{disabled:manual,value:manual?"default":filters.sort,onChange:ev=>update({...filters,sort:ev.target.value})},
        e("option",{value:"default"},"Group order"),e("option",{value:"desc"},"Largest first"),e("option",{value:"asc"},"Smallest first"))),
      e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>update(defaultFilters)},"Reset filters"),
      e("small",null,count+" / "+total+" groups · Filters keep the entire group when one matching video meets the criteria."));
  }

  function ReviewDialog({title,close,children}) {
    const ref=React.useRef(null);
    React.useEffect(()=>{ref.current.showModal();},[]);
    return e("dialog",{ref,className:"pdc-review",onCancel:close,"aria-label":title},
      e("div",{className:"pdc-vhead"},e("strong",null,title),e(Button,{size:"sm",variant:"outline-light",onClick:close},"Close")),children);
  }
  const fieldLabels={title:"Title",date:"Date",details:"Details",rating100:"Rating / 100",studio_id:"Studio",tag_ids:"Tags",performer_ids:"Performers",urls:"URLs"};
  const valueText=v=>Array.isArray(v)?v.join(", ")||"—":v??"—";
  function RemovalReview({trash,rows,quality,close,submit,locked,client}) {
    const [checked,setChecked]=React.useState(()=>new Set(rows.map(x=>x.id)));
    const [info,setInfo]=React.useState({});
    React.useEffect(()=>{
      let active=true;
      const ids=[...new Set(rows.flatMap(x=>[x.id,x.keep]).filter(Boolean))];
      (async()=>{
        for(let i=0; active && i<ids.length; i+=20){
          try {
            const r=await client.query({query:REMOVAL_INFO,variables:{ids:ids.slice(i,i+20)},fetchPolicy:"no-cache"});
            const scenes=r.data.findScenes.scenes;
            if(active)setInfo(old=>({...old,...Object.fromEntries(scenes.map(x=>[x.id,x]))}));
          } catch { /* leave the explicit unavailable warning in place */ }
        }
      })();
      return ()=>{active=false;};
    },[]);
    const warning=({id,keep})=>{
      if(!keep)return "Manual mode · No protected copy";
      const a=info[id],b=info[keep];
      if(!a||!b)return "Metadata not verified";
      const diff=["title","details","date","rating100"].filter(k=>a[k]!=null&&a[k]!==""&&a[k]!==b[k]);
      if(a.studio&&a.studio.id!==b.studio?.id)diff.push("studio");
      for(const k of ["tags","performers","urls"])
        if((a[k]||[]).some(x=>!(b[k]||[]).some(y=>(x.id??x)===(y.id??y))))diff.push(k);
      return diff.length?"Missing or different on kept copy: "+diff.join(", "):"";
    };
    return e(ReviewDialog,{title:trash?"Move to temporary trash":"Review permanent deletion",close},
      e("p",null,trash?"Files stay in DupChecker trash until you empty it. Stash entries and metadata are removed. Restore returns files only.":"Checked scenes and their files will be permanently deleted from disk. Metadata is not transferred."),
      rows.map(row=>e("div",{className:"pdc-removal",key:row.id},
        e("input",{type:"checkbox","aria-label":"Delete #"+row.id,checked:checked.has(row.id),onChange:()=>{
          const n=new Set(checked); n.has(row.id)?n.delete(row.id):n.add(row.id);setChecked(n);
        }}),sThumb(row.id,row.meta),
        e("div",null,e("strong",null,"#"+row.id+" · "+estimate([row.id],quality)),
          e("div",null,row.meta?.path||row.meta?.title||"Path unavailable"),
          row.keep && e("div",{className:"text-success"},"Keep #"+row.keep+" · "+row.keptName),
          e("div",{className:"text-warning"},warning(row))))),
      e("div",{className:"pdc-vhead pdc-confirm"},
        e("strong",null,checked.size+" selected · "+estimate([...checked],quality)),
        e(Button,{variant:"danger",disabled:locked||!checked.size,onClick:()=>submit([...checked])},(trash?"Move to trash (":"Delete permanently (")+checked.size+")")));
  }

  function MergeDialog({plan,close,apply,busy,error,blocked}) {
    const [fields,setFields]=React.useState([]);
    return e(ReviewDialog,{title:"Merge #"+plan.a+" → #"+plan.b,close},
      e("p",null,"Check only the changes you want. Lists keep existing entries. Files are never renamed."),
      !plan.changes.length && e("p",null,"No additional metadata available."),
      plan.changes.length>0 && e("div",{className:"pdc-diff"},
        e("strong",null,"Field"),e("strong",null,"Current"),e("strong",null,"Proposed"),
        plan.changes.map(x=>e(React.Fragment,{key:x.field},
          e("label",null,e("input",{type:"checkbox",checked:fields.includes(x.field),onChange:ev=>setFields(ev.target.checked?[...fields,x.field]:fields.filter(k=>k!==x.field))})," ",fieldLabels[x.field]),
          e("span",null,valueText(x.before)),e("span",null,valueText(x.after))))),
      blocked && e("p",null,"Preview only · Changes are disabled in the sample and during scans."),
      error && e("p",{role:"alert"},error),
      e(Button,{disabled:blocked||busy||!fields.length,onClick:()=>apply(fields)},"Apply selected ("+fields.length+")"));
  }
  function HistoryDialog({data,close,restore,next,busy,locked}) {
    const labels={trash_file:"File moved to trash",ignore_media:"Media ignored",restore_media:"Media restored",keep:"Keep picked",ignore:"Ignored",restore:"Restored",merge:"Merged",delete_file:"File deleted",remove_scene:"Scene removed"};
    return e(ReviewDialog,{title:"Review history",close},
      e("h5",null,"Ignored pairs · "+data.ignored.length),
      data.ignored.map(([a,b])=>e("div",{className:"pdc-event",key:a+"-"+b},
        e("span",null,"#"+a+" ↔ #"+b),e(Button,{size:"sm",disabled:busy||locked,onClick:()=>restore(a,b)},"Restore"))),
      e("h5",null,"Decisions"),
      !data.events.length && e("p",null,"No decisions recorded yet."),
      data.events.map(ev=>e("div",{key:ev.id,className:"pdc-event"},
        e("time",null,new Date(ev.at*1000).toLocaleString()),
        e("span",null,labels[ev.kind]||ev.kind," #"+ev.a,ev.b!=null?" → #"+ev.b:"",ev.fields.length?" · "+ev.fields.map(k=>fieldLabels[k]||k).join(", "):""))),
      data.more && e(Button,{onClick:()=>next(data.events[data.events.length-1].id),disabled:busy},"Older decisions"));
  }

  function QualityRow({items,quality,id}) {
    const specs=items.map(i=>{
      const q=quality[i.scene_id]||{};
      return {id:i.scene_id,pixels:q.w*q.h||0,br:q.br||0,duration:i.meta?.duration||0};
    });
    const mine=specs.find(v=>v.id===id);
    const badge=(key,title)=>{
      const values=specs.map(s=>s[key]);
      if (values.some(v=>!v) || Math.max(...values)===Math.min(...values)) return null;
      return mine[key]===Math.max(...values)?e("span",null,title):null;
    };
    return e("div",{className:"pdc-quality"},badge("pixels","Most pixels"),badge("br","Highest bitrate"),badge("duration","Longest"));
  }

  // Pair offsets stay in real seconds. Three-way playback needs a time
  // intersection on a shared reference, never just membership in one group.
  function playbackOptions(edges) {
    const options=[], byRef=new Map();
    for(const edge of edges) {
      const runs=edge.runs.map(r=>{
        const a=r.a_end-r.a_start,b=r.b_end-r.b_start;
        return {start:[r.a_start,r.b_start],span:Math.min(a,b),uneven:Math.abs(a-b)>Math.max(.5,.05*Math.min(a,b))};
      }).filter(r=>r.span>0);
      if(!runs.length) continue;
      const ids=[edge.a,edge.b];
      options.push({ids,runs,label:edge.level});
      for(let i=0;i<2;i++) {
        const list=byRef.get(ids[i])||[];
        list.push({id:ids[1-i],runs:runs.filter(r=>!r.uneven).map(r=>({ref:r.start[i],offset:r.start[1-i]-r.start[i],span:r.span}))});
        byRef.set(ids[i],list);
      }
    }
    const triples=new Map();
    for(const [ref,list] of byRef) {
      for(let i=0;i<list.length;i++) for(let j=i+1;j<list.length;j++) {
        const a=list[i],b=list[j],ids=[ref,a.id,b.id],key=[...ids].sort().join("/");
        const runs=[];
        for(const x of a.runs) for(const y of b.runs) {
          const t=Math.max(x.ref,y.ref), span=Math.min(x.ref+x.span,y.ref+y.span)-t;
          if(span>=.25) runs.push({start:[t,t+x.offset,t+y.offset],span});
        }
        if(!runs.length) continue;
        runs.sort((x,y)=>y.span-x.span);
        if(!triples.has(key)||runs[0].span>triples.get(key).runs[0].span)
          triples.set(key,{ids,runs,label:"3 videos · estimated"});
      }
    }
    return options.concat([...triples.values()]);
  }

  function Compare({ edges, items, close }) {
    const options=React.useMemo(()=>playbackOptions(edges),[edges]);
    const dialog=React.useRef(null), videos=React.useRef([]), epoch=React.useRef(0);
    const [pair,setPair]=React.useState(0),[part,setPart]=React.useState(0);
    const [playing,setPlaying]=React.useState(false),[error,setError]=React.useState("");
    const [pos,setPos]=React.useState(0),[ready,setReady]=React.useState(0);
    const {ids,runs}=options[pair], run=runs[part], span=run.span;
    const loaded=ready===(1<<ids.length)-1, triple=options.findIndex(o=>o.ids.length===3);
    const pause=()=>{
      epoch.current++;
      videos.current.forEach(v=>v?.pause());
      setPlaying(false);
    };
    const seek=t=>{
      t=Math.max(0,Math.min(span,t));
      ids.forEach((id,i)=>{const v=videos.current[i];if(v?.readyState)v.currentTime=run.start[i]+t;});
      setPos(t);
    };
    const changePair=n=>{
      if(n===pair)return;
      pause();setReady(0);setError("");setPos(0);setPart(0);setPair(n);
    };
    const passage=n=>{pause();setPart(n);setPos(0);if(n===part)seek(0);};
    React.useEffect(()=>{dialog.current.showModal();return ()=>{epoch.current++;};},[]);
    React.useEffect(()=>{if(loaded)seek(0);},[loaded,pair,part]);
    const play=async()=>{
      if(!loaded||error)return;
      const token=++epoch.current;
      if(pos>=span)seek(0);
      try {
        await Promise.all(ids.map((id,i)=>videos.current[i].play()));
        if(token===epoch.current)setPlaying(true);
      } catch(_) {
        if(token===epoch.current){pause();setError("Playback failed. Open the sources in Stash.");}
      }
    };
    const tick=()=>{
      if(!playing||!videos.current[0])return;
      const t=Math.max(0,videos.current[0].currentTime-run.start[0]);
      if(t>=span){pause();seek(span);return;}
      ids.forEach((id,i)=>{
        const v=videos.current[i];
        if(i&&v&&!v.seeking&&Math.abs(v.currentTime-run.start[i]-t)>.18)v.currentTime=run.start[i]+t;
      });
      setPos(t);
    };
    React.useEffect(()=>{
      if(!playing)return;
      const timer=setInterval(tick,100);
      return ()=>clearInterval(timer);
    },[playing,pair,part]);
    const keys=ev=>{
      if(ev.altKey||ev.ctrlKey||ev.metaKey||ev.target.closest("input,select,textarea"))return;
      if(ev.key===" "){ev.preventDefault();playing?pause():play();}
      if(["ArrowLeft","ArrowRight"].includes(ev.key)){ev.preventDefault();seek(pos+(ev.key==="ArrowLeft"?-5:5));}
    };
    return e("dialog",{className:"pdc-compare",ref:dialog,onCancel:close,onKeyDown:keys,"aria-label":"Compare videos"},
      e("div",{className:"pdc-vhead"},
        e("select",{"aria-label":"Pair",value:pair,onChange:ev=>changePair(+ev.target.value)},
          options.map((o,i)=>e("option",{key:i,value:i},o.ids.map(id=>"#"+id).join(" ↔ ")+" · "+o.label))),
        e("select",{"aria-label":"Passage",value:part,onChange:ev=>passage(+ev.target.value)},
          runs.map((x,i)=>e("option",{key:i,value:i},"Passage "+(i+1)+" · "+x.start.map(fmtTime).join(" / ")))),
        triple>=0&&e(Button,{size:"sm",onClick:()=>changePair(ids.length===3?0:triple)},ids.length===3?"Back to pair":"Compare three"),
        e(Button,{onClick:close},"Close")),
      ids.length===3 && e("p",null,"Estimated alignment using overlapping matches on #"+ids[0]+". Check visually."),
      run.uneven && e("p",null,"Different matched lengths. Playback limited to the shorter range."),
      e("div",{className:"pdc-players"+(ids.length===3?" pdc-three":"")},ids.map((id,i)=>e("div",{key:pair+"-"+id},
        e("video",{ref:v=>{videos.current[i]=v;},src:"/scene/"+id+"/stream",muted:!!i,playsInline:true,preload:"metadata",
          onLoadedMetadata:()=>setReady(v=>v|(1<<i)),onEnded:pause,
          onError:()=>{pause();setError("Stream unavailable. Open the sources in Stash.");}}),
        e("a",{href:"/scenes/"+id,target:"_blank",rel:"noreferrer"},"#"+id+" · "+fmtTime(run.start[i]+pos))))),
      e("div",{className:"pdc-tracks"},ids.map((id,i)=>{
        const duration=items.find(m=>m.scene_id===id)?.meta?.duration||Math.max(...runs.map(x=>x.start[i]+x.span),1);
        const pct=t=>Math.min(100,100*t/duration)+"%";
        return e("div",{className:"pdc-track",key:id},e("span",null,"#"+id),
          e("div",{className:"pdc-rail"},runs.map((x,n)=>e("button",{key:n,type:"button",
            title:"Passage "+(n+1)+" · "+fmtTime(x.start[i])+" – "+fmtTime(x.start[i]+x.span),
            "aria-label":"Scene "+id+" passage "+(n+1),"aria-pressed":n===part,
            style:{left:pct(x.start[i]),width:pct(x.span)},onClick:()=>passage(n)})),
            e("i",{style:{left:pct(run.start[i]+pos)}})),e("span",null,fmtTime(duration)));
      })),
      error&&e("p",{role:"alert"},error),
      e("div",{className:"pdc-vhead"},
        e(Button,{disabled:!loaded||!!error,onClick:playing?pause:play},(playing?"Pause ":"Play ")+(ids.length===3?"all":"both")),
        e("input",{type:"range","aria-label":"Shared position",min:0,max:span,step:.05,value:pos,disabled:!loaded,style:{flex:1},onChange:ev=>seek(+ev.target.value)}),
        fmtTime(pos)+" / "+fmtTime(span)),
      e("small",null,"Choose a colored passage · Space play/pause · ← → 5 s · Esc close"));
  }

  function suggestion(items,quality) {
    if(items.some(m=>!(m.meta?.duration>0)))return null;
    const max=Math.max(...items.map(m=>m.meta.duration));
    const pool=items.filter(m=>max-m.meta.duration<=Math.min(5,max*.01));
    const pixels=m=>{const q=quality[m.scene_id];return q?q.w*q.h:0;};
    const bitrate=m=>quality[m.scene_id]?.br||0;
    if(pool.length>1&&pool.some(m=>!pixels(m)))return null;
    pool.sort((a,b)=>pixels(b)-pixels(a)||bitrate(b)-bitrate(a)||b.meta.duration-a.meta.duration);
    const [top,next]=pool;
    let reason="Longest by more than the tolerance";
    if(next){
      if(pixels(top)>pixels(next))reason="Similar length · most pixels";
      else if(bitrate(next)&&bitrate(top)>bitrate(next))reason="Similar length and resolution · highest bitrate";
      else return null;
    }
    return {id:top.scene_id,reason};
  }

  function SampleRemoval({ids,groups,quality,close,simulate}) {
    const byId=new Map(groups.flatMap(membersOf).map(m=>[m.scene_id,m]));
    return e(ReviewDialog,{title:"Simulate removal",close},
      e("p",null,"Test only. No scene, file or metadata will be changed. The simulated removal lasts until you undo it or reload."),
      ids.map(id=>e("div",{key:id,className:"pdc-event"},e("span",null,"#"+id+" · ",sLink(id,byId.get(id)?.meta)),estimate([id],quality))),
      e("p",null,"Estimated size · "+estimate(ids,quality)),
      e(Button,{onClick:simulate},"Simulate "+ids.length+" removal"+(ids.length>1?"s":"")));
  }

  function DecodeProgress({data}) {
    const pct=data.duration>0?Math.min(100,100*data.seconds/data.duration):null;
    return e("div",{className:"pdc-decode"},e("strong",null,"FFmpeg · #"+data.scene_id),
      e("progress",{max:100,value:pct??undefined}),fmtTime(data.seconds),
      pct!=null&&" / "+fmtTime(data.duration)+" · "+pct.toFixed(1)+"%");
  }

  function useReviewKeys(video) {
    React.useEffect(()=>{
      if(!video)return;
      const key=ev=>{
        if(ev.ctrlKey||ev.altKey||ev.metaKey||ev.repeat||document.querySelector("dialog[open],.modal.show")||
           ev.target.closest("input,textarea,select,[contenteditable=true]"))return;
        const cards=[...document.querySelectorAll(".pdc-page .pdc-video-group")];
        if(!cards.length)return;
        const here=ev.target.closest(".pdc-video-group");
        const idx=here?cards.indexOf(here):cards.findIndex(c=>c.getBoundingClientRect().bottom>100);
        const k=ev.key.toLowerCase();
        if(k==="j"||k==="k"){
          ev.preventDefault();
          const target=cards[Math.max(0,Math.min(cards.length-1,idx+(here?(k==="j"?1:-1):0)))];
          target.focus({preventScroll:true});target.scrollIntoView({block:"center"});
        }else if(here&&k==="c"){
          ev.preventDefault();here.querySelector(".pdc-open-compare")?.click();
        }else if(here&&/^[1-9]$/.test(k)){
          const btn=here.querySelectorAll(".pdc-tile")[Number(k)-1]?.querySelector(".pdc-pick");
          if(btn&&!btn.disabled){ev.preventDefault();btn.click();here.focus({preventScroll:true});}
        }
      };
      document.addEventListener("keydown",key);
      return ()=>document.removeEventListener("keydown",key);
    },[video]);
  }

  function reviewOrder(groups, ranks) {
    if (!ranks) return groups;
    // Keep split components adjacent even if the longest video was dismissed.
    const rank = c => membersOf(c).reduce((n,m)=>Math.min(n,ranks.get(m.scene_id) ?? Infinity),Infinity);
    return groups.map(c=>({c,n:rank(c)})).sort((a,b)=>a.n-b.n).map(x=>x.c);
  }

  const VideoCard = ({ cluster, keeperId, keepLabel, dates, quality, selected, onToggle, onAll, onSetKeeper, onTransfer, onIgnore, onLocalIgnore, onBlock, onRemove, busy, manual, locked }) => {
    const [compare, setCompare] = React.useState(null);
    const parent = cluster.parent, items = [parent, ...cluster.members];
    const rows = items.filter(m=>m.scene_id!==keeperId);
    const all = rows.length > 0 && rows.every(m=>selected.has(m.scene_id));
    const edges = (cluster.edges || []).filter(edge=>edge.runs?.some(r=>r.a_end>r.a_start&&r.b_end>r.b_start));
    const tip=suggestion(items,quality);
    return e("section",{className:"pdc-cluster pdc-video-group",tabIndex:0},
      e("div",{className:"pdc-vhead"},
        e("strong",null,items.length+" files · "+edges.length+" matched pairs"),
        !manual && e("span",{title:"Logical sizes of non-kept files. Actual free space may differ."},
          "Potential savings " + estimate(rows.map(m=>m.scene_id),quality)),
        e(Button,{size:"sm",className:"pdc-open-compare",disabled:!edges.length,onClick:()=>setCompare(edges)},"Compare"),
        !sampleMode && e(Button,{size:"sm",variant:"outline-warning",disabled:locked,onClick:()=>onBlock(items.map(x=>x.scene_id))},"Ignore group"),
        !sampleMode && !manual && e(Button,{size:"sm",variant:"outline-danger",disabled:locked,onClick:()=>onRemove(rows.map(x=>x.scene_id))},"Delete "+rows.length+" duplicate"+(rows.length===1?"":"s")),
        e(Form.Check,{type:"checkbox",disabled:locked,checked:all,label:"Select all",onChange:()=>onAll(cluster,!all,keeperId)})),
      tip && e("div",{className:"pdc-tip"},
        e("span",null,"Suggested #"+tip.id+" · "+tip.reason),
        !manual && tip.id!==keeperId && e(Button,{size:"sm",disabled:locked||busy,onClick:()=>onSetKeeper(parent.scene_id,tip.id)},"Keep suggestion")),
      e("details",{className:"pdc-pairlist"},
        e("summary",null,"Ignore a match · Choose a pair"),
        (cluster.edges||[]).map(edge=>e("div",{key:edge.a+"-"+edge.b,className:"pdc-event"},
          e("span",null,"#"+edge.a+" ↔ #"+edge.b+" · "+edge.level,edge.confidence!=null?" · "+Math.round(edge.confidence*100)+"%":""),
          e(Button,{variant:"outline-warning",size:"sm",disabled:locked||busy,onClick:()=>onIgnore(edge.a,edge.b)},"Ignore pair")))),
      compare && e(Compare,{edges:compare,items,close:()=>setCompare(null)}),
      e("div",{className:"pdc-grid"},items.map(m=>{
        const id=m.scene_id, keep=id===keeperId, q=quality[id], meta=m.meta||{};
        const match=m.level ? LEVELS[m.level].label + " · " + Math.round(100*m.confidence)+"%" : "Longest";
        return e("article",{className:"pdc-tile"+(keep?" is-keep":selected.has(id)?" is-picked":""),key:id},
          e("div",{className:"pdc-tag"},keep?keepLabel:match),
          sThumb(id,meta),sLink(id,meta),e("small",null,"#"+id),
          e(QualityRow,{items,quality,id}),
          e("div",null,[meta.duration?fmtTime(meta.duration):null,qLabel(q),q&&q.br?(q.br/1e6).toFixed(1)+" Mbps":null].filter(Boolean).join(" · ")),
          e("div",null,estimate([id],quality),dates[id]?" · "+fmtDate(dates[id]):""),
          e("div",null,keep?match:m.coverage_b!=null?Math.round(m.coverage_b*100)+"% matched":"Reference"),
          e("div",{className:"pdc-vhead"},
            !manual && e(Button,{size:"sm",className:"pdc-pick",variant:keep?"success":"outline-success",disabled:locked||keep,onClick:()=>onSetKeeper(parent.scene_id,id)},keep?"Kept":"Keep"),
            !manual && e(Button,{size:"sm",variant:"outline-info",title:"Preview selected fields without renaming",disabled:keep||busy,onClick:()=>onTransfer(id,keeperId)},"Merge"),
            !sampleMode && e(Button,{size:"sm",variant:"outline-warning",disabled:locked,title:"Hide only current matches for this video. Restore pairs in History.",onClick:()=>onLocalIgnore(cluster,id)},"Ignore in this group"),
            !sampleMode && e(Button,{size:"sm",variant:"outline-danger",disabled:locked||keep,onClick:()=>onRemove([id])},"Delete file"),
            e(Form.Check,{type:"checkbox",label:"Select",disabled:locked||keep,checked:!keep&&selected.has(id),onChange:()=>onToggle(id)})));
      })));
  };

  // ---- image cluster card (grid) ------------------------------------------ //
  // Auto keep modes: the keeper tile is highlighted and not selectable, other
  // tiles get a checkbox + Keep override. Manual: no keeper - every tile
  // (largest included) gets a checkbox.
  const ImageCard = ({ cluster, keeperId, selected, onToggle, onSetKeeper, onDeleteCluster, busy, manual }) => {
    const px = (m) => m && m.w && m.h ? `${m.w}x${m.h}` : "";
    const ckey = cluster.parent.image_id;
    const items = [{ id: cluster.parent.image_id, meta: cluster.parent.meta, d: cluster.parent.d }]
      .concat(cluster.members.map((m) => ({ id: m.image_id, meta: m.meta, d: m.d })));
    const keeper = manual ? null : (keeperId || cluster.parent.image_id);
    const dupCount = items.length - 1;
    return e("div", { className: "pdc-cluster" },
      e("div", { className: "pdc-img-grid" },
        items.map((it) => {
          const isKeep = !manual && it.id === keeper;
          return e("div", { key: it.id,
            className: "pdc-img-item" + (isKeep ? " pdc-keep-item" : (selected.has(it.id) ? " pdc-sel" : "")) },
            e("a", { href: `/images/${it.id}`, target: "_blank", rel: "noreferrer" },
              e("img", { className: "pdc-img-tile", loading: "lazy", src: `/image/${it.id}/thumbnail`,
                alt: (it.meta && it.meta.title) || `Image ${it.id}` })),
            e("div", { className: "pdc-img-foot" },
              isKeep
                ? e(Badge, { variant: "success", bg: "success" }, "KEEP")
                : e(React.Fragment, null,
                    e(Form.Check, { type: "checkbox", checked: selected.has(it.id),
                      onChange: () => onToggle(it.id), className: "pdc-check", title: "select for delete" }),
                    manual ? null : e(Button, { size: "sm", variant: "outline-success", className: "pdc-keepbtn",
                      onClick: () => onSetKeeper(ckey, it.id), title: "keep this one instead" }, "Keep")),
              it.d === 0 ? e(Badge, { variant: "danger", bg: "danger", title: "identical phash" }, "exact") : null,
              e("span", { className: "pdc-px" }, px(it.meta))));
        })),
      e("div", { className: "pdc-cluster-foot" },
        manual
          ? e("span", { className: "pdc-count" }, `${items.length} files - free selection`)
          : e(React.Fragment, null,
              e("span", { className: "pdc-count" }, `${dupCount} duplicate${dupCount === 1 ? "" : "s"} - keeping #${keeper}`),
              e(Button, { size: "sm", variant: "danger", disabled: busy, onClick: () => onDeleteCluster(ckey) },
                `Delete ${dupCount} dup${dupCount === 1 ? "" : "s"}`))));
  };

  // ---- main page --------------------------------------------------------- //
  const PartialDupPage = () => {
    const client = useApolloClient();
    const [media, setMedia] = React.useState("video");   // 'video' | 'image'
    const [vClusters, setVClusters] = React.useState([]);
    const [iClusters, setIClusters] = React.useState([]);
    const [iSummary, setISummary] = React.useState(null);
    const [dryRun, setDryRun] = React.useState(true);
    const [skipGal, setSkipGal] = React.useState(true);
    const [excludeIds, setExcludeIds] = React.useState("");
    const [layout,setLayout]=React.useState("grid");
    const [simulate,setSimulate]=React.useState(null);
    const [hidden,setHidden]=React.useState(new Set());
    useReviewKeys(media==="video");
    const [filters,setFilters]=React.useState(defaultFilters);
    const reviewRanks = React.useRef(null);
    const [bin,setBin]=React.useState(null);
    const [imageReview,setImageReview]=React.useState(null);
    const [removal,setRemoval]=React.useState(null);
    const [blacklist,setBlacklist]=React.useState(null);
    const [history,setHistory]=React.useState(null);
    const [merge,setMerge]=React.useState(null);
    const [mergeError,setMergeError]=React.useState("");
    const [preview,setPreview] = React.useState([]);
    const [live,setLive] = React.useState(false);
    const [pending,setPending] = React.useState(false);
    const [status, setStatus] = React.useState(null);
    const [tab, setTab] = React.useState("ALL");
    const [selected, setSelected] = React.useState(() => new Set());
    const [keepers, setKeepers] = React.useState(() => ({}));  // image cluster -> chosen keeper id
    const [vKeepers, setVKeepers] = React.useState(() => ({})); // video cluster -> chosen keeper scene id
    const [keepMode, setKeepMode] = React.useState("LONGEST"); // LONGEST | BEST | NEWEST | OLDEST | MANUAL
    const [iKeepMode, setIKeepMode] = React.useState("LARGEST"); // LARGEST | NEWEST | OLDEST | MANUAL
    const [iMatch, setIMatch] = React.useState("normal");       // normal | strict | exact
    const [dates, setDates] = React.useState(() => ({}));      // scene id -> created date (epoch ms)
    const [quality, setQuality] = React.useState(() => ({}));  // scene id -> {w,h,br,size}
    const [err, setErr] = React.useState(null);
    const [busy, setBusy] = React.useState(false);
    const [showHelp, setShowHelp] = React.useState(false);
    const [showFilters,setShowFilters]=React.useState(false);
    const [showSettings, setShowSettings] = React.useState(false);
    const [cfg, setCfg] = React.useState(null);        // full backend config
    const [draft, setDraft] = React.useState(() => ({})); // unsaved field edits
    const [cfgMsg, setCfgMsg] = React.useState(null);  // transient "Saved" note
    const [navPref, setNavPref] = React.useState(getNavPrefLocal);
    const [jobId, setJobId] = React.useState(null);  // Stash Job Queue id of our running task, if known
    const [visibleCount, setVisibleCount] = React.useState(CLUSTERS_PAGE_SIZE); // groups rendered so far
    const aliveRef = React.useRef(true);
    const mediaRef = React.useRef(media);
    mediaRef.current = media;

    const run = React.useCallback(async (action, extra) => {
      const resp = await client.mutate({ mutation: RUN_OPERATION,
        variables: { id: PLUGIN_ID, args: Object.assign({ action }, extra || {}) } });
      return resp && resp.data && resp.data.runPluginOperation;
    }, [client]);

    const loadDates = React.useCallback(async (cs, attempt) => {
      const ids = Array.from(new Set(cs.flatMap((c) =>
        [c.parent.scene_id].concat(c.members.map((m) => m.scene_id))))).map(Number);
      if (!ids.length) return;
      try {
        const r = await client.query({ query: SCENE_DATES, variables: { ids }, fetchPolicy: "no-cache" });
        const map = {}, qmap = {};
        (((r.data || {}).findScenes || {}).scenes || []).forEach((s) => {
          const f = (s.files && s.files[0]) || {};
          const d = Date.parse(s.created_at || f.mod_time || "");
          if (!isNaN(d)) map[Number(s.id)] = d;
          if (s.files && s.files.length)
            qmap[Number(s.id)] = { files:s.files, w: f.width || 0, h: f.height || 0,
              br: f.bit_rate || 0, size: Number(f.size) || 0 };
        });
        if (aliveRef.current) { setDates(old=>({...old,...map})); setQuality(old=>({...old,...qmap})); }
      } catch (ex) {
        // Stash's SQLite can be briefly locked during a scan - retry a couple
        // of times instead of silently losing dates/quality for this load.
        const n = attempt || 0;
        if (n < 2 && aliveRef.current) {
          setTimeout(() => { if (aliveRef.current) loadDatesRef.current(cs, n + 1); }, 4000);
        } else {
          console.warn(`${LOG} scene info unavailable`, ex);
        }
      }
    }, [client]);
    const loadDatesRef = React.useRef(loadDates);
    loadDatesRef.current = loadDates;
    const loadVideo = React.useCallback(async () => {
      try {
        const r = await run("clusters");
        if (!aliveRef.current) return;
        const cs = (r && r.clusters) || [];
        setVClusters(cs);
        loadDates(cs);
      }
      catch (ex) { if (aliveRef.current) setErr(ex.message || String(ex)); }
    }, [run, loadDates]);
    const iMatchRef = React.useRef(iMatch);
    iMatchRef.current = iMatch;
    const loadImage = React.useCallback(async (matchKey) => {
      try {
        const mk = matchKey || iMatchRef.current;
        const mode = IMATCH_MODES.find((m) => m.key === mk);
        const args = mode && mode.md != null ? { max_distance: mode.md } : {};
        const r = await run("image_clusters", args);
        if (!aliveRef.current) return;
        setIClusters((r && r.clusters) || []);
        setISummary((r && r.summary) || null);
        if (r && r.summary && typeof r.summary.dry_run === "boolean") setDryRun(r.summary.dry_run);
      } catch (ex) { if (aliveRef.current) setErr(ex.message || String(ex)); }
    }, [run]);
    const switchIMatch = (k) => { setIMatch(k); setSelected(new Set()); setKeepers({}); setVisibleCount(CLUSTERS_PAGE_SIZE); loadImage(k); };

    const applyConfig = React.useCallback((c) => {
      if (!c) return;
      setCfg(c);
      if (typeof c.gallery_dry_run === "boolean") setDryRun(c.gallery_dry_run);
      if (typeof c.gallery_skip_in_gallery === "boolean") setSkipGal(c.gallery_skip_in_gallery);
      setExcludeIds((c.gallery_exclude_ids || []).join(","));
    }, []);
    const loadConfig = React.useCallback(async () => {
      try {
        const c = await run("get_config");
        if (aliveRef.current) applyConfig(c);
      } catch (ex) { /* non-fatal */ }
    }, [run, applyConfig]);

    React.useEffect(() => {
      aliveRef.current = true;
      let prev = false, revision = null;
      const poll = async () => {
        if (!aliveRef.current) return;
        try {
          const s = await run("scan_status");
          if (!aliveRef.current) return;
          setStatus(s);
          if (s && s.running && s.preview_revision && revision !== s.started_at + ":" + s.preview_revision) {
            const data = await run("clusters",{preview:true});
            if (!aliveRef.current) return;
            setPreview(data.clusters); loadDatesRef.current(data.clusters);
            revision = s.started_at + ":" + s.preview_revision;
          }
          if (prev && !(s && s.running)) {
            setLive(false); setPreview([]); revision = null;
            if (s && s.scope === "video") {
              reviewRanks.current = null;
              if (mediaRef.current === "video") setSelected(new Set());
              await loadVideo();
            } else if (mediaRef.current === "image") await loadImage();
            if (aliveRef.current) setJobId(null);  // job finished/stopped - stop tracking it
          }
          prev = !!(s && s.running);
        } catch (ex) { /* transient */ }
        if (aliveRef.current) setTimeout(poll, 3000);
      };
      loadVideo(); loadImage(); loadConfig(); poll();
      return () => { aliveRef.current = false; };
    }, [run, loadVideo, loadImage, loadConfig]);

    const switchMedia = (m) => { setMedia(m); setSelected(new Set()); setTab("ALL"); setErr(null); setJobId(null); setVisibleCount(CLUSTERS_PAGE_SIZE); };
    // Starts the scan as a native Stash Task (runPluginTask), so it's tracked
    // in Stash's own Job Queue - visible, cancellable, with its own
    // completion notification - on top of this page's own progress polling.
    const control = async (action,extra) => {
      setPending(true); setErr(null);
      try {
        await run(action,extra);
        setStatus(await run("scan_status"));
      } catch(ex) { setErr(ex.message||String(ex)); }
      finally { setPending(false); }
    };
    const startScan = async () => {
      setErr(null);
      try {
        const name = TASK_NAME[media === "image" ? "image" : "video"];
        const resp = await client.mutate({ mutation: RUN_TASK, variables: { id: PLUGIN_ID, name } });
        const jid = resp && resp.data && resp.data.runPluginTask;
        setJobId(jid || null);
        setTimeout(() => run("scan_status").then(setStatus), 400);
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const cancelScan = async () => {
      if (!window.confirm("Cancel the running scan? Progress made so far (indexed scenes/images) is kept.")) return;
      setErr(null);
      try {
        let jid = jobId;
        if (!jid) {
          // Lost across a page reload - recover it from Stash's own Job Queue
          // by matching our task's name in the job description.
          const name = TASK_NAME[media === "image" ? "image" : "video"];
          const r = await client.query({ query: JOB_QUEUE, fetchPolicy: "no-cache" });
          const jobs = (r.data && r.data.jobQueue) || [];
          const j = jobs.find((x) => x.status === "RUNNING" && (x.description || "").includes(name));
          jid = j && j.id;
        }
        if (!jid) { setErr("Could not find the running job - cancel it from Stash's own Job Queue instead."); return; }
        await client.mutate({ mutation: STOP_JOB, variables: { jobId: jid } });
        setJobId(null);
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const resetScan = async () => {
      setErr(null);
      setJobId(null);
      try { await run("reset"); setStatus(await run("scan_status")); } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const toggleDryRun = async () => {
      const nv = !dryRun;
      setDryRun(nv);
      try { await run("set_config", { config: { gallery_dry_run: nv } }); } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const toggleSkipGal = async () => {
      const nv = !skipGal;
      setSkipGal(nv);
      try { await run("set_config", { config: { gallery_skip_in_gallery: nv } }); } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const applyExclude = async () => {
      const ids = excludeIds.split(",").map((s) => parseInt(s.trim(), 10)).filter((n) => !isNaN(n));
      try { await run("set_config", { config: { gallery_exclude_ids: ids } }); setExcludeIds(ids.join(",")); }
      catch (ex) { setErr(ex.message || String(ex)); }
    };

    const saveSettings = async () => {
      const updates = {};
      for (const f of CFG_FIELDS) {
        if (!(f.k in draft)) continue;
        let v = draft[f.k];
        if (f.type === "number") { v = parseFloat(v); if (isNaN(v)) continue; }
        else if (f.type === "int") { v = parseInt(v, 10); if (isNaN(v)) continue; }
        if (f.min != null && v < f.min) v = f.min;
        if (f.max != null && v > f.max) v = f.max;
        updates[f.k] = v;
      }
      if (!Object.keys(updates).length) { setCfgMsg("Nothing to save"); return; }
      setErr(null);
      try {
        const c = await run("set_config", { config: updates });
        applyConfig(c); setDraft({});
        setCfgMsg("Saved - applies to the next scan");
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const resetSettings = async () => {
      if (!window.confirm("Reset ALL plugin settings to their defaults?")) return;
      setErr(null);
      try {
        const c = await run("reset_config");
        applyConfig(c); setDraft({});
        setCfgMsg("Defaults restored");
      } catch (ex) { setErr(ex.message || String(ex)); }
    };

    const toggle = (id) => setSelected((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
    // Select/deselect every item of the cluster except the keeper (parent included).
    const selAll = (cluster, on, keeperId) => setSelected((p) => {
      const n = new Set(p);
      [cluster.parent.scene_id].concat(cluster.members.map((m) => m.scene_id))
        .filter((id) => id !== keeperId)
        .forEach((id) => on ? n.add(id) : n.delete(id));
      return n;
    });
    const setVKeeper = (ckey, id) => {
      const current=vClusters.find(c=>c.parent.scene_id===ckey);
      const old=current && keeperOf(current);
      if (old && old!==id) run("review",{kind:"keep",a:old,b:id}).catch(ex=>setErr(ex.message||String(ex)));
      setVKeepers((k) => Object.assign({}, k, { [ckey]: id }));
      setSelected((p) => { const n = new Set(p); n.delete(id); return n; });
    };
    // Which scene a video cluster keeps. MANUAL protects nothing (free
    // selection, returns null); otherwise a per-group Keep pick wins, then the
    // mode rule (newest/oldest by created date), then the parent (longest).
    const keeperOf = (c) => {
      if (keepMode === "MANUAL") return null;
      const o = vKeepers[c.parent.scene_id];
      const all = [c.parent.scene_id].concat(c.members.map((m) => m.scene_id));
      if (o != null && all.includes(o)) return o;
      if (keepMode === "NEWEST" || keepMode === "OLDEST") {
        const dated = all.filter((id) => dates[id] != null);
        if (dated.length)
          return dated.reduce((a, b) =>
            (keepMode === "NEWEST" ? dates[b] > dates[a] : dates[b] < dates[a]) ? b : a);
      }
      if (keepMode === "BEST") {
        const rated = all.filter((id) => quality[id] != null);
        if (rated.length)
          return rated.reduce((a, b) => qScore(quality[b]) > qScore(quality[a]) ? b : a);
      }
      return c.parent.scene_id;
    };
    const keepLabelFor = (c) =>
      vKeepers[c.parent.scene_id] != null ? "KEEP - your pick"
        : keepMode === "NEWEST" ? "KEEP - newest"
        : keepMode === "OLDEST" ? "KEEP - oldest"
        : keepMode === "BEST" ? "KEEP - best quality"
        : "KEEP - longest";
    // Changing mode re-derives every keeper, so drop manual picks and the
    // selection (an id selected for delete may have just become a keeper).
    const switchKeepMode = (m) => { if(m==="MANUAL") setFilters(f=>({...f,sort:"default"})); setKeepMode(m); setVKeepers({}); setSelected(new Set()); };
    // Global select-all: ticks every non-keeper of every group at once,
    // following the active keep mode. Not offered in MANUAL (no keeper rule).
    const dupIdsOf = (c) => {
      const k = keeperOf(c);
      return [c.parent.scene_id].concat(c.members.map((m) => m.scene_id)).filter((id) => id !== k);
    };
    const selectAllDups = (cs) => setSelected((p) => {
      const n = new Set(p);
      cs.forEach((c) => dupIdsOf(c).forEach((id) => n.add(id)));
      return n;
    });
    const updateFilters = next => {
      setFilters(next); setSelected(new Set()); setVisibleCount(CLUSTERS_PAGE_SIZE);
    };
    const openHistory = async before => {
      setBusy(true);
      try {
        const data=await run("history",{before:before||0});
        setHistory(old=>before&&old?{...data,events:[...old.events,...data.events]}:data);
      } catch(ex) {setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const rememberOrder = () => {
      reviewRanks.current = {tab,filters,keepMode,ranks:new Map(clusters.flatMap((c,i)=>
        membersOf(c).map(m=>[m.scene_id,i])))};
    };
    const ignoreInGroup = async (cluster,a) => {
      const peers = [...new Set(cluster.edges.filter(x=>x.a===a||x.b===a).map(x=>x.a===a?x.b:x.a))];
      if (!peers.length || !window.confirm("Ignore #"+a+" only in this group?\nCurrent matches: "+peers.map(id=>"#"+id).join(", ")+
        "\nNew matches are still allowed. Restore individual pairs in History. No files will be deleted.")) return;
      setBusy(true); setErr(null);
      try {
        await run("review",{kind:"ignore_in_group",a,peers});
        rememberOrder();
        setSelected(new Set());
        await loadVideo();
      } catch(ex) {setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const decide = async (kind,a,b) => {
      if (kind==="ignore" && !window.confirm("Ignore this direct match (#"+a+" ↔ #"+b+") in future scans? Restore it from History. Other matching pairs may still link these videos.")) return;
      setBusy(true);setErr(null);
      try {
        await run("review",{kind,a,b});
        if (kind==="ignore") rememberOrder();
        setSelected(new Set()); setVKeepers({});
        await loadVideo();
        if (kind==="restore") await openHistory();
      } catch(ex) {setHistory(null);setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const transferMeta = async (a,b) => {
      setBusy(true);setErr(null);setMergeError("");
      try {setMerge(await run("preview_merge",{a,b}));}
      catch(ex) {setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const applyMerge = async fields => {
      setBusy(true);
      try {
        await run("merge",{a:merge.a,b:merge.b,token:merge.token,fields});
        setMerge(null); await loadVideo();
      } catch(ex) {setMergeError(ex.message||String(ex));}
      finally {setBusy(false);}
    };

    const mediaList=async(kind="list",ids=[])=>{
      if(kind==="block"&&!window.confirm("Ignore "+ids.length+" video(s) in all current and future matches? No files will be deleted. Restore from Ignored media.\n"+ids.map(id=>"#"+id).join(", ")))return;
      setBusy(true);setErr(null);
      try {
        const data=await run("media_list",{kind,scene_ids:ids});
        if(kind==="block") rememberOrder();
        if(kind!=="block")setBlacklist(data.items);
        if(kind!=="list"){
          setSelected(new Set());await loadVideo();
        }
      }catch(ex){setBlacklist(null);setErr(ex.message||String(ex));}
      finally{setBusy(false);}
    };
    const trash = cfg?.temporary_trash !== false;
    const trashAction = async (kind,key) => {
      if(busy) return;
      setBusy(true); setErr(null);
      try {
        const result=await run("trash",{kind,key,token:bin?.token});
        if(!result?.items) throw Error("Unable to read trash. Refresh the page.");
        setBin(result);
      } catch(ex) {setBin(null);setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const toggleTrash = async () => {
      setBusy(true);setErr(null);
      try {applyConfig(await run("set_config",{config:{temporary_trash:!trash}}));}
      catch(ex){setErr(ex.message||String(ex));}
      finally {setBusy(false);}
    };
    const deleteSelected = async (requested=null) => {
      if(media==="video"&&(!Array.isArray(requested)||videoLocked||sampleMode||busy||pending))return;
      const included=new Set(media==="video"?clusters.flatMap(c=>membersOf(c).map(i=>i.scene_id)):[]);
      let ids = Array.from(media==="video"?requested:selected).filter(id=>media!=="video"||included.has(id));
      // Belt and braces: never delete a current keeper, whatever the selection says.
      const ks = new Set(media === "video" ? vClusters.map(keeperOf) : iClusters.map(keeperOfImg));
      ids = ids.filter((id) => !ks.has(id));
      if(media==="video" && (ids.length!==requested.length||removal.some(x=>x.keep!==keeperOf(x.group)))){
        setRemoval(null);setErr("Selection changed. Review the group again.");return;
      }
      if (!ids.length) return;
      if(media==="image"){setImageReview(ids);return;}
      setRemoval(null);
      setBusy(true); setErr(null);
      try {
        const r = await run("delete_scenes", {scene_ids:ids,delete_file:true,trash});
        const gone = new Set((r && r.deleted) || []);
        const key = media === "image" ? "image_id" : "scene_id";
        const setC = media === "image" ? setIClusters : setVClusters;
        const keepersMap = media === "image" ? keepers : vKeepers;
        // Drop deleted items; if the parent itself was deleted, promote the chosen
        // keeper (or the first survivor) so the cluster stays coherent.
        setC((cs) => cs.map((c) => {
          const members = c.members.filter((m) => !gone.has(m[key]));
          if (!gone.has(c.parent[key]))
            return members.length ? Object.assign({}, c, { members }) : null;
          if (!members.length) return null;
          const kid = keepersMap[c.parent[key]];
          let idx = members.findIndex((m) => m[key] === kid);
          if (idx < 0) idx = 0;
          const np = members[idx];
          return Object.assign({}, c, {
            parent: { [key]: np[key], meta: np.meta },
            members: members.filter((_, i) => i !== idx),
          });
        }).filter(Boolean));
        setSelected(new Set());
        if (media === "video") await loadVideo();
        if (r && r.failed && r.failed.length) setErr(r.failed.map(f=>"#"+(f.scene_id||f.image_id)+" "+f.error).join(" · "));
      } catch (ex) { setErr(ex.message || String(ex)); }
      finally { setBusy(false); }
    };

    const setKeeper = (ckey, id) => {
      setKeepers((k) => Object.assign({}, k, { [ckey]: id }));
      setSelected((p) => { const n = new Set(p); n.delete(id); return n; });
    };
    // Which image a cluster keeps: MANUAL protects nothing; else a per-group
    // Keep pick wins, then the mode rule, then the parent (largest).
    const keeperOfImg = (c) => {
      if (iKeepMode === "MANUAL") return null;
      const o = keepers[c.parent.image_id];
      if (o != null) return o;
      if (iKeepMode === "NEWEST" || iKeepMode === "OLDEST") {
        const dated = [c.parent].concat(c.members)
          .map((x) => ({ id: x.image_id, t: Date.parse((x.meta || {}).date || "") }))
          .filter((x) => !isNaN(x.t));
        if (dated.length)
          return dated.reduce((a, b) =>
            (iKeepMode === "NEWEST" ? b.t > a.t : b.t < a.t) ? b : a).id;
      }
      return c.parent.image_id; // LARGEST: backend already ranks the parent
    };
    const switchIKeepMode = (m) => { setIKeepMode(m); setKeepers({}); setSelected(new Set()); };
    const selectAllImgDups = () => setSelected((p) => {
      const n = new Set(p);
      iClusters.forEach((c) => imgDups(c).forEach((id) => n.add(id)));
      return n;
    });
    const afterImgDelete = async (r) => {
      setSelected(new Set()); setKeepers({});
      await loadImage();
      if (r && r.failed && r.failed.length) setErr(r.failed.map(f=>"#"+f.image_id+" "+f.error).join(" · "));
    };
    const imgDups = (c) => {
      const k = keeperOfImg(c);
      return [c.parent.image_id].concat(c.members.map((m) => m.image_id)).filter((id) => id !== k);
    };
    const deleteImgCluster = async (ckey) => {
      if (iKeepMode === "MANUAL") return; // no keeper rule to apply
      const c = iClusters.find((x) => x.parent.image_id === ckey);
      if (!c) return;
      const ids = imgDups(c);
      if (!ids.length) return;
      setImageReview(ids);
    };
    const deleteAllImgDups = async () => {
      if (iKeepMode === "MANUAL") return; // use the selection + Delete bar instead
      const ids = iClusters.flatMap(imgDups);
      if (!ids.length) return;
      setImageReview(ids);
    };
    const confirmImages = async () => {
      const ids=imageReview;
      setImageReview(null);setBusy(true);setErr(null);
      try {await afterImgDelete(await run("delete_images",{image_ids:ids,delete_file:true,trash}));}
      catch(ex){setErr(ex.message||String(ex));}
      finally{setBusy(false);}
    };

    const running = status && status.running;
    const parked = !!status?.parked;
    const videoLocked = !!running && !parked;
    const showPreview = live && !parked && running && media === "video";
    const source = showPreview ? preview : !sampleMode||!hidden.size ? vClusters : vClusters.flatMap(c=>{
      const edges=c.edges.filter(x=>!hidden.has(x.a)&&!hidden.has(x.b));
      if(!edges.length)return [];
      const active=new Set(edges.flatMap(x=>[x.a,x.b]));
      const kept=membersOf(c).filter(m=>active.has(m.scene_id));
      return [{...c,parent:kept[0],members:kept.slice(1),edges}];
    });
    const order = reviewRanks.current;
    const clusters = media === "image" ? iClusters
      : reviewOrder(filterGroups(source,tab,filters,quality,keeperOf),
          order && order.tab===tab && order.filters===filters && order.keepMode===keepMode ? order.ranks : null);
    const visibleClusters = clusters.slice(0, visibleCount);

    const canEdit=!busy&&!pending&&!videoLocked&&!showPreview;
    const reviewRows=media==="video"&&!sampleMode?clusters.flatMap(group=>{
      const keep=keeperOf(group), all=membersOf(group);
      const kept=all.find(m=>m.scene_id===keep)?.meta;
      return all.filter(m=>m.scene_id!==keep).map(m=>({group,id:m.scene_id,meta:m.meta,keep,keptName:kept?.title||kept?.path||""}));
    }):[];
    const picked=reviewRows.filter(x=>selected.has(x.id));
    const pickedIds=picked.map(x=>x.id);
    const removeButton=()=>e(Button,{size:"sm",variant:"danger",disabled:!canEdit||!picked.length,
      onClick:()=>setRemoval(picked)},"Delete selected ("+picked.length+")");
    const tabBtn = (k, l) => e(Button, { key: k, size: "sm",
      variant: tab === k ? "primary" : "outline-secondary", className: "pdc-tab",
      onClick: () => { setSelected(new Set()); setTab(k); setVisibleCount(CLUSTERS_PAGE_SIZE); } }, l);
    const mediaBtn = (k, l) => e(Button, { key: k, size: "sm",
      variant: media === k ? "primary" : "outline-light", onClick: () => switchMedia(k) }, l);

    const scan = status || {};
    const counts = (done, total) => (done || 0) + "/" + (total || 0);
    const step = scan.pause_pending && !scan.paused ? 'Pausing after current operation' : {
      enumerating: "Reading scene list",
      fallback: "FFmpeg fallback for scene " + scan.current_scene,
      indexing: "Indexing " + counts(scan.scenes_done, scan.scenes_total),
      shortlisting: "Building candidates " + counts(scan.shortlist_done, scan.shortlist_total),
      matching: "Comparing pairs " + counts(scan.pairs_done, scan.pairs_total),
      confirming: "Deep confirmation " + counts(scan.confirmed, scan.confirm_total),
      "img-matching": "Comparing " + scan.images_total + " images",
    }[scan.phase] || scan.phase;
    const paused = running && scan.paused;
    const progress = paused
      ? e("span", { className:"pdc-paused", role:"status" },
          scan.external_pause ? "⏸ Paused outside Stash" : "⏸ Paused", " · ", step,
          scan.confirm_total ? " (" + (100*(scan.confirmed||0)/scan.confirm_total).toFixed(1) + "%)" : "")
      : running
      ? e("span", { className: "pdc-status" }, e(Spinner, { animation: "border", size: "sm" }), " " + step)
      : scan.phase === "done"
        ? e("span", { className: "pdc-status" }, scan.scope === "images"
            ? (scan.image_dups || 0) + " image pairs" : (scan.groups || 0) + " video matches" +
              (scan.confirmation_stop ? " (deep confirmation limit reached)" : ""))
        : scan.phase === "interrupted" ? "Interrupted. Start again to reuse indexed scenes."
        : scan.phase === "error" ? e("span", { className: "pdc-error" }, scan.error)
        : null;

    const filterCount=Object.keys(defaultFilters).filter(k=>filters[k]!==defaultFilters[k]).length;
    const trashSwitch=()=>e("label",{className:"pdc-bin-pref"+(trash?"":" text-warning")},
        e("input",{type:"checkbox",checked:trash,disabled:busy||!cfg,onChange:toggleTrash}),
        trash?"Use temporary trash":"Trash off · permanent deletion");
    return e("div", { className: "pdc-page" },
      e("div", { className: "pdc-header" },
        e("h3", null, sampleMode ? "DupChecker · Test · 0.18.0" : "DupChecker"),
        sampleMode ? e("p", {className:"pdc-sub"}, "Test sample · Removal is simulated · Stash metadata is read-only · ",
          e("a",{href:"/partial-duplicates"},"Back to main index")) :
        e("div",{className:"pdc-media"},mediaBtn("video","Videos"),mediaBtn("image","Images")),
        e("div",{className:"pdc-tools"},
          media==="video" && e(Button,{size:"sm",variant:"link",onClick:()=>openHistory()},"History"),
          !sampleMode && media==="video" && e(Button,{size:"sm",variant:"link",disabled:busy,onClick:()=>mediaList()},"Ignored media"),
          !sampleMode && e(Button,{size:"sm",variant:trash?"outline-light":"outline-warning",disabled:busy,onClick:()=>trashAction("list")},trash?"Trash":"Trash · off"),
          !sampleMode && e(Button,{size:"sm",variant:"outline-secondary",disabled:parked,onClick:()=>setShowSettings(v=>!v)}, "Settings"),
          !sampleMode && e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>setShowHelp(v=>!v)},showHelp?"Hide help":"Help"))),
      e("div", { className: "pdc-toolbar" },
        !sampleMode && !running && e(Button, { variant: "primary", size:"sm", onClick: startScan },
          media === "image" ? "Scan images" : "Scan videos"),
        media === "video" && !running && e(Button,{disabled:pending||busy,onClick:()=>control("reconfirm")},"Confirm only"),
        media === "video" && !running && scan.reconfirm && ["interrupted","error"].includes(scan.phase) &&
          e(Button,{disabled:pending,onClick:()=>control("reconfirm",{resume:true})},"Resume checkpoint"),
        parked && e(Button,{variant:"success",disabled:pending||busy||selected.size>0,title:"Clear selections or finish review before resuming",onClick:()=>control("reconfirm",{resume:true})},"Resume confirmation"),
        running && !scan.external_pause && scan.scope === "video" && scan.worker_alive && e(Button,{disabled:pending,
          onClick:()=>control("pause_video",{paused:!scan.pause_pending})},scan.pause_pending?"Resume":"Pause"),
        running && !parked && media==="video" && scan.preview_revision>0 && e(Button,{onClick:()=>setLive(!live)},
          live?"Back to saved groups":"Preview · "+preview.length+" groups"),
        progress,
        running && jobId && !paused && !scan.reconfirm ? e(Button, { size: "sm", variant: "outline-danger", onClick: cancelScan,
          title: "Stops the job in Stash's own Job Queue (same as cancelling it from there)" },
          "Cancel scan") : null,
        (status && !parked && status.running && status.worker_alive === false)
          ? e(Button, { size: "sm", variant: "warning", onClick: resetScan }, "Reset stuck scan") : null,
        parked && e("small",null,selected.size?"Clear or review your selection to resume.":"Checkpoint saved")),
      running && scan.decode && e(DecodeProgress,{data:scan.decode}),
      simulate && e(SampleRemoval,{ids:simulate,groups:vClusters,quality,close:()=>setSimulate(null),simulate:()=>{
        setHidden(new Set([...hidden,...simulate]));setSimulate(null);setSelected(new Set());setVKeepers({});
      }}),
      bin && e(ReviewDialog,{title:"Temporary trash · "+bin.items.length+" files",close:()=>setBin(null)},
        trashSwitch(),
        running && !parked && e("p",null,"Restore and empty are available when the scan finishes or saves a checkpoint."),
        e("p",null,bin.items.length?"Restore puts the file back at its original path. Rescan in Stash to import it again. Original metadata is not restored.":"Trash is empty."),
        bin.items.map(x=>e("div",{className:"pdc-event",key:x.key},
          e("div",{style:{overflowWrap:"anywhere"}},e("strong",null,x.kind+" #"+x.id+" · "+bytes(x.size)+" · "+new Date(x.at*1000).toLocaleString()),
            e("div",null,x.path),!x.ready&&e("span",{className:"text-warning"},"Unconfirmed file · check before restoring")),
          e(Button,{size:"sm",disabled:busy||videoLocked,onClick:()=>trashAction("restore",x.key)},"Restore file"))),
        !!bin.items.length && e("div",{className:"pdc-confirm pdc-vhead"},
          e("strong",null,bytes(bin.items.reduce((n,x)=>n+x.size,0))+" · Permanently delete all files listed above?"),
          e(Button,{variant:"danger",disabled:busy||videoLocked||bin.items.some(x=>!x.ready),onClick:()=>trashAction("empty")},"Empty trash ("+bin.items.length+")"))),
      imageReview && e(ReviewDialog,{title:trash?"Move images to trash":"Permanent deletion",close:()=>setImageReview(null)},
        e("p",null,trash?"Files can be restored. Stash records and metadata will be removed.":"These images and files will be permanently deleted."),
        e("p",null,imageReview.map(id=>"#"+id).join(", ")),
        e(Button,{variant:"danger",disabled:busy,onClick:confirmImages},(trash?"Move to trash (":"Delete permanently (")+imageReview.length+")")),
      removal && e(RemovalReview,{trash,rows:removal,quality,client,locked:!canEdit,close:()=>setRemoval(null),submit:deleteSelected}),
      blacklist && e(ReviewDialog,{title:"Ignored media ("+blacklist.length+")",close:()=>setBlacklist(null)},
        e("p",null,"Hidden from all matches until restored. Files remain in Stash."),
        !blacklist.length && e("p",null,"No ignored videos."),
        blacklist.map(x=>e("div",{className:"pdc-event",key:x.scene_id},
          e("div",{style:{overflowWrap:"anywhere"}},"#"+x.scene_id+" · "+(x.title||x.path||""),e("small",null," ",x.path)),
          e(Button,{size:"sm",disabled:!canEdit,onClick:()=>mediaList("restore",[x.scene_id])},"Restore")))),
      history && e(HistoryDialog,{data:history,close:()=>setHistory(null),busy,locked:videoLocked,next:openHistory,restore:(a,b)=>decide("restore",a,b)}),
      merge && e(MergeDialog,{plan:merge,close:()=>setMerge(null),apply:applyMerge,busy,error:mergeError,blocked:sampleMode||running}),
      showPreview && e('p',{role:'status'},'Provisional matches · comparison only. Final groups may change.'),
      showHelp ? e("div", { className: "pdc-help" },
        e("div", { className: "pdc-help-head" }, e("strong", null, "Help"),
          e(Button, { size: "sm", variant: "outline-secondary", onClick: () => setShowHelp(false) }, "Close")),
        e("p",null,"J / K · Navigate groups   ·   C · Compare   ·   1–9 · Keep   ·   ",e("a",{href:NATIVE_ROUTE},"Built-in checker")),
        renderHelp()) : null,
      showSettings ? (() => {
        const groups = [];
        CFG_FIELDS.forEach((f) => { if (!groups.includes(f.g)) groups.push(f.g); });
        const fieldVal = (f) => f.k in draft ? draft[f.k] : (cfg && cfg[f.k] != null ? String(cfg[f.k]) : "");
        const setField = (k, v) => { setDraft((d) => Object.assign({}, d, { [k]: v })); setCfgMsg(null); };
        return e("div", { className: "pdc-help pdc-settings" },
          e("div", { className: "pdc-help-head" },
            e("strong", null, "Plugin settings"),
            e("div", { className: "pdc-set-actions" },
              cfgMsg ? e("span", { className: "pdc-set-msg" }, cfgMsg) : null,
              e(Button, { size: "sm", variant: "success", disabled: !Object.keys(draft).length,
                onClick: saveSettings }, "Save"),
              e(Button, { size: "sm", variant: "outline-warning", onClick: resetSettings }, "Reset defaults"),
              e(Button, { size: "sm", variant: "outline-secondary", onClick: () => setShowSettings(false) }, "Close"))),
          e("section", { className: "pdc-set-sec" },
            e("h4", null, "File removal"),
            trashSwitch()),
          e("section", { className: "pdc-set-sec" },
            e("h4", null, "Navbar (this browser)"),
            e("div", { className: "pdc-set-grid" },
              e("label", { className: "pdc-set-field" },
                e("span", { className: "pdc-set-lbl" }, "Show the plugin in the top bar as"),
                e(Form.Control, { as: "select", size: "sm", value: isNavPref(navPref) ? navPref : "",
                  onChange: (ev) => { setNavPref(ev.target.value); setNavPrefStored(ev.target.value); } },
                  e("option", { value: "" },
                    `Follow Settings > Plugins${navPrefServer ? ` (currently: ${navPrefServer})` : " (not set = both)"}`),
                  NAV_PREFS.map((p) => e("option", { key: p[0], value: p[0] }, p[1]))),
                e("span", { className: "pdc-set-help" },
                  "browser override of the server-wide 'Top bar access' setting; applies on the next navigation or reload")))),
          cfg == null ? e("p", null, "Loading config...")
            : groups.map((g) => e("section", { key: g, className: "pdc-set-sec" },
                e("h4", null, g),
                e("div", { className: "pdc-set-grid" },
                  CFG_FIELDS.filter((f) => f.g === g).map((f) =>
                    e("label", { key: f.k, className: "pdc-set-field", title: f.help || "" },
                      e("span", { className: "pdc-set-lbl" }, f.label),
                      f.type === "select"
                        ? e(Form.Control, { as: "select", size: "sm", value: fieldVal(f),
                            onChange: (ev) => setField(f.k, ev.target.value) },
                            f.opts.map((o) => e("option", { key: o[0], value: o[0] }, o[1])))
                        : e(Form.Control, { type: f.type === "text" ? "text" : "number", size: "sm",
                            value: fieldVal(f), min: f.min, max: f.max,
                            step: f.step != null ? f.step : (f.type === "int" ? 1 : undefined),
                            onChange: (ev) => setField(f.k, ev.target.value) }),
                      f.help ? e("span", { className: "pdc-set-help" }, f.help) : null))))),
          e("p", { className: "pdc-set-note" },
            "Settings apply to the NEXT scan. FFmpeg paths and image/gallery thresholds are on ",
            e("a", { href: "/settings?tab=plugins" }, "Settings > Plugins"),
            "; gallery dry-run / skip toggles live in the Images toolbar."));
      })() : null,
      scan.omitted>0 && e("p",null,scan.omitted+" pairs skipped after review or library changes."),
      scan.external_pause && running && e("p",{className:"pdc-note"},
        "This worker was suspended on the host. Its progress is saved. Stash queue controls do not apply."),
      (scan.errors || scan.confirm_failed) ? e("details", { className:"pdc-issues" },
        e("summary", null, [scan.errors && (scan.errors+" skipped scenes"), scan.confirm_failed && (scan.confirm_failed+" unverified pairs")].filter(Boolean).join(" · ")),
        scan.confirm_failed > 0 && e("p",null,"Video confirmation failed for these pairs. Earlier matches remain provisional."),
        ...(scan.failures || []).map(item=>e("div",{key:item.id},
          e("a",{href:"/scenes/"+item.id,target:"_blank",rel:"noreferrer"},"Scene "+item.id)," — ",item.reason)),
        scan.errors > (scan.failures||[]).length && e("small",null,"Only the first reported scenes are listed.")) : null,
      err ? e("div",{className:"pdc-error",role:"alert"},String(err).replace(/^Error:\s*/i,""),
        e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>setErr(null)},"Dismiss")) : null,
      media === "video"
        ? e(React.Fragment, null,
            e("div",{className:"pdc-results"},
              e("div",{className:"pdc-tabs"},tabBtn("ALL","All ("+source.length+")"),
                tabBtn("DUPLICATE","Duplicate"),tabBtn("PART","Part"),tabBtn("CUT","Cut/Montage")),
              e("div",{className:"pdc-options"},
                e(Button,{size:"sm",variant:filterCount?"primary":"outline-secondary","aria-expanded":showFilters,
                  onClick:()=>setShowFilters(x=>!x)}, "Filters"+(filterCount?" ("+filterCount+")":"")),
                e("label",null,"View",e("select",{"aria-label":"View",value:layout,onChange:ev=>setLayout(ev.target.value)},
                  ["grid","list","compact"].map(mode=>e("option",{key:mode,value:mode},mode[0].toUpperCase()+mode.slice(1))))))),
            showFilters && e(ReviewFilters,{filters,update:updateFilters,total:source.length,count:clusters.length,manual:keepMode==="MANUAL"}),
            e("div", { className: "pdc-keepbar pdc-review-tools" },
              e("strong",null,clusters.length+(clusters.length===1?" group":" groups")),
              e("label",null,"Keep",e("select",{"aria-label":"Keep",value:keepMode,onChange:ev=>switchKeepMode(ev.target.value)},
                KEEP_MODES.map(m=>e("option",{key:m.key,value:m.key},m.label)))),
              keepMode==="MANUAL" && e("small",{className:"text-warning"},"Manual selection · no protected copy"),
              sampleMode && e("small",null,"Select a video to simulate removal. Ignore a match hides only the link."),
              !!hidden.size && e(Button,{size:"sm",onClick:()=>{setHidden(new Set());setSelected(new Set());setVKeepers({});}},"Undo simulation ("+hidden.size+")"),
              canEdit && keepMode !== "MANUAL" ? (() => {
                const n = clusters.reduce((a, c) => a + dupIdsOf(c).length, 0);
                return n > 0 ? e(Button, { size: "sm", variant: "outline-secondary", className: "pdc-selall",
                  onClick: () => selectAllDups(clusters),
                  title: "tick every non-kept file of every group, following the keep mode" },
                  `Select all duplicates (${n})`) : null;
              })() : null))
        : e(React.Fragment, null,
            e("div", { className: "pdc-keepbar" },
              e("span", { className: "pdc-keeplbl" }, "Keep:"),
              IKEEP_MODES.map((m) => e(Button, { key: m.key, size: "sm",
                variant: iKeepMode === m.key ? "success" : "outline-secondary",
                className: "pdc-tab", onClick: () => switchIKeepMode(m.key) }, m.label)),
              e("span", { className: "pdc-keeplbl pdc-matchlbl" }, "Match:"),
              IMATCH_MODES.map((m) => e(Button, { key: m.key, size: "sm",
                variant: iMatch === m.key ? "primary" : "outline-secondary",
                className: "pdc-tab", onClick: () => switchIMatch(m.key),
                title: m.key === "exact" ? "identical phash only (distance 0)"
                  : m.key === "strict" ? "near-identical (distance <= 2)"
                  : "up to the configured duplicate threshold" }, m.label)),
              e("span", { className: "pdc-keephint" },
                iKeepMode === "MANUAL" ? "free selection: tick anything in every group, the largest included"
                : iKeepMode === "LARGEST" ? "keeps the biggest image of each group (resolution, then size)"
                : `keeps the ${iKeepMode === "NEWEST" ? "most recently" : "earliest"} added image of each group`),
              iKeepMode !== "MANUAL" ? (() => {
                const n = iClusters.reduce((a, c) => a + imgDups(c).length, 0);
                return n > 0 ? e(Button, { size: "sm", variant: "outline-danger", className: "pdc-selall",
                  onClick: selectAllImgDups,
                  title: "tick every non-kept image of every group, following the keep mode" },
                  `Select all duplicates (${n})`) : null;
              })() : null),
            e("div", { className: "pdc-imgbar" },
              iSummary ? e("span", { className: "pdc-status" },
                `${iSummary.dup_pairs || 0} dup pairs - ${iSummary.similar_clusters || 0} similar clusters - `
                + `${iSummary.galleries_created || 0} galleries${(iSummary.planned_galleries || 0) ? ` (${iSummary.planned_galleries} planned)` : ""}`) : null,
              e(Form.Check, { type: "switch", id: "pdc-dry", className: "pdc-dry",
                checked: !dryRun, onChange: toggleDryRun,
                label: dryRun
                  ? "Group similar images into galleries: OFF (scan only reports)"
                  : "Group similar images into galleries: ON (created on next scan)" }),
              e(Form.Check, { type: "switch", id: "pdc-skipgal", className: "pdc-dry",
                checked: skipGal, onChange: toggleSkipGal,
                label: "Ignore images already in a gallery" }),
              e(Form.Control, { type: "text", size: "sm", className: "pdc-exclude",
                placeholder: "Skip gallery IDs (e.g. 3,17)", value: excludeIds,
                onChange: (ev) => setExcludeIds(ev.target.value), onBlur: applyExclude }),
              iKeepMode !== "MANUAL" ? (() => { const n = iClusters.reduce((a, c) => a + imgDups(c).length, 0);
                return n > 0 ? e(Button, { variant: "danger", size: "sm", disabled: busy, onClick: deleteAllImgDups },
                  `Delete all duplicates (${n})`) : null; })() : null)),
      media==="video" && !sampleMode ? (picked.length>0 && !showPreview && e("div",{className:"pdc-delbar pdc-floating"},
        e("strong",null,picked.length+" selected · "+estimate(pickedIds,quality)),
        e(Button,{size:"sm",variant:"outline-light",onClick:()=>setSelected(new Set())},"Clear"),
        e(Button,{size:"sm",variant:"outline-warning",disabled:!canEdit,onClick:()=>mediaList("block",pickedIds)},"Ignore selected"),
        removeButton())) :
      !showPreview && selected.size > 0
        ? e("div", { className: "pdc-delbar" },
            e("span", null, `${selected.size} selected`, media==='video'?' · '+estimate([...selected].filter(id=>!vClusters.some(c=>keeperOf(c)===id)),quality):null),
            sampleMode ? e(Button,{variant:"warning",size:"sm",disabled:videoLocked||busy||pending,onClick:()=>{
              const protectedIds=new Set(clusters.map(keeperOf));
              const ids=clusters.flatMap(membersOf).map(m=>m.scene_id).filter(id=>selected.has(id)&&!protectedIds.has(id));
              if(ids.length)setSimulate(ids);
            }},"Preview removal") :
            e(Button, { variant: "danger", size: "sm", disabled: sampleMode || busy || pending || (videoLocked && media==='video'), onClick: deleteSelected },
              busy ? "Deleting..." : `Delete ${selected.size} ${media === "image" ? "image" : "file"}(s) `),
            e(Button, { variant: "outline-secondary", size: "sm", disabled: busy, onClick: () => setSelected(new Set()) }, "Clear"))
        : null,
      clusters.length === 0
        ? e("div", { className: "pdc-empty" }, media==="video" && source.length ? "No groups match these filters." : running ? "Scanning..."
            : `No ${media} duplicates yet. Run a scan.`)
        : e(React.Fragment, null,
            e("div", { className: "pdc-clusters pdc-layout-"+layout },
              media === "image"
                ? visibleClusters.map((c) => e(ImageCard, { key: c.parent.image_id, cluster: c,
                    keeperId: keeperOfImg(c), selected, onToggle: toggle,
                    manual: iKeepMode === "MANUAL",
                    onSetKeeper: setKeeper, onDeleteCluster: deleteImgCluster, busy }))
                : visibleClusters.map((c) => e(VideoCard, { key: c.parent.scene_id, cluster: c,
                    keeperId: keeperOf(c), keepLabel: keepLabelFor(c), dates, quality, selected,
                    manual: keepMode === "MANUAL", busy, locked: videoLocked||busy||pending,
                    onLocalIgnore:ignoreInGroup,onBlock:ids=>mediaList("block",ids),onRemove:ids=>setRemoval(reviewRows.filter(x=>ids.includes(x.id))),
                    onToggle: toggle, onAll: selAll, onSetKeeper: setVKeeper, onIgnore:(a,b)=>decide("ignore",a,b), onTransfer: transferMeta }))),
            clusters.length > visibleCount
              ? e("div", { className: "pdc-loadmore" },
                  e("span", { className: "pdc-loadmore-note" },
                    `Showing ${visibleClusters.length} of ${clusters.length} group(s)`),
                  e(Button, { variant: "outline-secondary", size: "sm",
                    onClick: () => setVisibleCount((n) => n + CLUSTERS_PAGE_SIZE) },
                    `Load ${Math.min(CLUSTERS_PAGE_SIZE, clusters.length - visibleCount)} more`),
                  e(Button, { variant: "outline-secondary", size: "sm",
                    onClick: () => setVisibleCount(clusters.length) }, "Show all"))
              : null));
  };

  // ---- nav entries ------------------------------------------------------- //
  const NavButton = () =>
    e(Button, { className: "nav-utility minimal", title: "Partial Duplicate Checker",
      variant: "secondary", onClick: () => navigateTo(ROUTE) }, e(Icon, { icon: FA.faClone }));

  try { api.register.route(ROUTE, PartialDupPage); }
  catch (ex) { console.error(`${LOG} register.route failed`, ex); }
  try {
    if (!sampleMode) api.patch.before("MainNavBar.UtilityItems", function (props) {
      if (getNavPref() === "menu") return [{ children: props.children }];
      return [{ children: e(React.Fragment, null, props.children, e(NavButton, null)) }];
    });
  } catch (ex) { console.error(`${LOG} navbar patch failed`, ex); }
  try {
    api.patch.before("MainNavBar.MenuItems", function (props) {
      if (sampleMode) return [{children:e(React.Fragment,null,props.children,
        e("a",{href:ROUTE,className:"nav-link pdc-test-link",title:"Isolated review sample"},"DupChecker Test"))}];
      if (getNavPref() === "icon") return [{ children: props.children }];
      const link = e("div", { key: "pdc-menu", className: "nav-link pdc-menu-link", role: "button",
        onClick: () => navigateTo(ROUTE), title: "Partial Duplicate Checker" },
        e(Icon, { icon: FA.faClone }), e("span", { className: "pdc-menu-label" }, "Partial Dup"));
      return [{ children: e(React.Fragment, null, props.children, link) }];
    });
  } catch (ex) { console.error(`${LOG} menu patch failed`, ex); }

  console.log(`${LOG} plugin loaded (v0.18.0)`);
})();
