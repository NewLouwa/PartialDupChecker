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
  // Only translate UI literals. Never transform filenames, titles or API values.
  const LANG_KEY = "partial_dup_checker.language";
  // Until a language is chosen here, that of the Stash interface.
  let language = "en", chosen = null, onLanguage = null;
  try { chosen = window.localStorage.getItem(LANG_KEY); } catch {}
  if (chosen==="fr") language="fr";
  const tr = (en,fr) => language==="fr" ? fr : en;
  const locale = () => tr("en-US","fr-FR");
  const { Button, Badge, Spinner, Form } = api.libraries.Bootstrap;
  const { gql, useApolloClient } = api.libraries.Apollo;
  const { Icon } = api.components;
  const FA = api.libraries.FontAwesomeSolid;

  const PLUGIN_ID = "partial_dup_checker";
  const sampleMode = PLUGIN_ID === "pdc_preview_016";
  const ROUTE = sampleMode ? "/partial-duplicates-preview" : "/partial-duplicates";
  const NATIVE_ROUTE = "/sceneDuplicateChecker";
  const LOG = "[partialdup]";

  const LEVELS = () => ({
    DUPLICATE: { label: tr("Duplicate", "Doublon"), variant: "danger" },
    PART: { label: tr("Part", "Extrait"), variant: "warning" },
    CUT: { label: tr("Cut/Montage", "Coupe/Montage"), variant: "info" },
  });

  const HELP = [
    { t: "Overview", c: [
      ["p", "Finds duplicates Stash's built-in checker can't see. Videos: clips, cuts " +
        "and montages taken from videos you already have. Images: near-duplicates (crops/" +
        "resizes/re-encodes) plus visually-similar groups. It never changes your library " +
        "until you request changes such as deletion, metadata merging or gallery creation."],
    ]},
    { t: "Quick start", c: [
      ["ol", [
        "Pick Videos or Images at the top. Change Language to Français for French controls.",
        "Pause a video scan and wait for the saved checkpoint before continuing your review. Resume confirmation reuses saved work for unchanged videos.",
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
        "Select copies and review the removal dialog. Temporary trash restores files only. Permanent deletion cannot be undone.",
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
        "By default files are moved to Trash until scheduled expiry or manual emptying. Restoring a file does not recover Stash metadata. " +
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
        ["Does it change my library?", "Video scans read your library. Gallery creation, metadata merges and removal change Stash when enabled or confirmed."],
        ["Where do I run it?", "This page, or Settings > Tasks > Plugin Tasks - either way it's the same " +
          "Stash Task, tracked in Stash's Job Queue with a progress bar and completion notification."],
        ["Can I cancel a scan?", "Yes - the Cancel scan button here, or Stop on the job from Stash's own " +
          "Job Queue (bell icon). Work already indexed is kept; re-scanning later resumes from there."],
      ]],
    ]},
  ];

  const HELP_FR = [
    {t:"Premiers pas",c:[["ol",[
      "Choisissez Vidéos ou Images. Lancez une analyse depuis DupChecker ou les tâches Stash.",
      "Dans chaque groupe, vérifiez les passages communs avec Comparer. Un montage peut contenir des passages uniques.",
      "La copie à conserver est entourée de vert. Le mode manuel désactive cette protection."
    ]]]},
    {t:"Vidéos et réglages",c:[["dl",[
      ["Doublon, extrait et montage","Ces catégories indiquent respectivement une similitude globale, un passage continu commun ou plusieurs passages partagés. Vérifiez avant toute suppression."],
      ["Hybride","Les vignettes servent à présélectionner les paires. FFmpeg vérifie les candidates. Le mode rapide utilise les vignettes, le mode approfondi décode chaque scène."],
      ["Précision","Un intervalle court améliore la précision temporelle. Réduire la distance de Hamming rend la comparaison plus stricte. Les limites de traitement peuvent laisser des résultats provisoires."],
      ["Pause","Attendez la confirmation de l’enregistrement avant de quitter. La reprise de la confirmation réutilise les résultats des fichiers inchangés. Une pause avant cette étape peut relancer la présélection."],
      ["Confirmer uniquement","Vérifie les correspondances indexées sans réindexer la bibliothèque."],
      ["Filtres","Un groupe reste entier dès qu’une correspondance satisfait les critères. Vérifiez les éléments cochés, y compris dans les groupes non affichés."]
    ]]]},
    {t:"Trier et restaurer",c:[["ul",[
      "Ignorer dans ce groupe masque les liens actuels. Rétablissez les paires dans Historique. Ignorer la sélection masque les vidéos dans toutes les recherches jusqu’à leur réintégration depuis Médias ignorés.",
      "Fusionner permet de copier les champs cochés vers la scène conservée. Vérifiez le sens de la flèche avant de valider.",
      "Pour supprimer plusieurs fichiers, cochez-les puis ouvrez Supprimer la sélection. Relisez les chemins et décochez les fichiers à conserver.",
      "La corbeille temporaire permet de restaurer le fichier seul. Réanalysez son dossier dans Stash. Les anciennes métadonnées ne sont pas restaurées. Vider la corbeille ou supprimer sans corbeille est irréversible."
    ]]]},
    {t:"Images",c:[["p","Le seuil de distance des empreintes règle la détection des doublons. La création de galeries d’images similaires est facultative. Vérifiez son état et les exclusions avant l’analyse."]]},
    {t:"Raccourcis",c:[["p","J et K parcourent les groupes. C ouvre la comparaison. Les chiffres 1 à 9 choisissent la copie à conserver. Espace commande la lecture, les flèches déplacent de cinq secondes et Échap ferme la fenêtre."]]}
  ];
  const renderHelp = () => tr(HELP,HELP_FR).map((s, i) =>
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
        scenes { id created_at files { id path mod_time width height bit_rate size } }
      }
    }
  `;

  const KEEP_MODES = () => [
    { key: "LONGEST", label: tr("Longest", "La plus longue") },
    { key: "BEST", label: tr("Best quality", "Meilleure qualité") },
    { key: "NEWEST", label: tr("Newest", "Plus récent") },
    { key: "OLDEST", label: tr("Oldest", "Plus ancien") },
    { key: "MANUAL", label: tr("Manual", "Manuel") },
  ];
  // Quality ranking: resolution first, bitrate as tiebreak, then file size.
  const qScore = (q) => q ? (q.w || 0) * (q.h || 0) * 1e7 + (q.br || 0) + (q.size || 0) / 1e6 : -1;
  const qLabel = (q) => q && q.w && q.h ? `${q.w}x${q.h}` : "";

  const IKEEP_MODES = () => [
    { key: "LARGEST", label: tr("Largest", "La plus grande") },
    { key: "NEWEST", label: tr("Newest", "Plus récent") },
    { key: "OLDEST", label: tr("Oldest", "Plus ancien") },
    { key: "MANUAL", label: tr("Manual", "Manuel") },
  ];
  // View-time match filter over the stored pairs (phash hamming distance).
  const IMATCH_MODES = () => [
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
  const CFG_FIELDS = () => [
    { g: tr("Video scan", "Analyse vidéo"), k: "mode", label: tr("Scan mode", "Mode d’analyse"), type: "select", opts: [
        ["hybrid", tr("Hybrid - sprites shortlist, ffmpeg confirms (recommended)", "Hybride — présélection par vignettes, confirmation par FFmpeg (recommandé)")],
        ["fast", tr("Fast - sprite thumbnails only (~30s granularity)", "Rapide — vignettes uniquement (précision d’environ 30 s)")],
        ["deep", tr("Deep - ffmpeg-decode every scene (slow, most accurate)", "Approfondi — décodage de chaque scène par FFmpeg (lent, plus précis)")]] },
    { g: tr("Video scan", "Analyse vidéo"), k: "acceleration", label: tr("Adaptive acceleration", "Accélération adaptative"), type:"select", opts:[
        ["auto",tr("Auto · GPU if available","Auto · GPU si disponible")],
        ["remote-hevc",tr("Remote GPU for HEVC only","GPU distant pour HEVC uniquement")],
        ["remote",tr("Remote NVIDIA GPU · optional worker","GPU NVIDIA distant · service optionnel")],
        ["cpu",tr("Adaptive CPU only","CPU adaptatif uniquement")],
        ["off",tr("Off · FFmpeg defaults","Désactivée · réglages FFmpeg")]],
      help:tr("Remote modes require a trusted worker and mutual TLS. Falls back to CPU.","Le GPU distant requiert un service de confiance et TLS mutuel. Repli sur CPU.") },
    { g: tr("Video scan", "Analyse vidéo"), k:"remote_access", label:tr("Remote GPU media access","Accès aux vidéos du GPU distant"), type:"select", opts:[
        ["shared",tr("Internal · read shared files directly (default)","Interne · lecture directe du partage (par défaut)")],
        ["transfer",tr("Encrypted temporary transfer","Transfert temporaire chiffré")]],
      help:tr("Internal never uploads a video. Transfer sends one file at a time and removes it after processing. Unavailable files stay on CPU.","En interne, aucune copie vidéo. Le transfert envoie un fichier à la fois et le supprime après traitement. En cas d’échec, le CPU prend le relais.") },
    { g: tr("Video scan", "Analyse vidéo"), k: "deep_interval_s", label: tr("Deep sampling interval (s)", "Intervalle d’échantillonnage (s)"), type: "number", min: 0.5, max: 30, step: 0.5,
      help: tr("ffmpeg sampling cadence; lower = finer matches, slower scan", "Réduire l’intervalle améliore la précision et ralentit l’analyse.") },
    { g: tr("Video scan", "Analyse vidéo"), k: "min_match_seconds", label: tr("Min match length (s)", "Durée minimale commune (s)"), type: "number", min: 0, max: 300, step: 1,
      help: tr("reject matches whose longest shared run is shorter than this", "Écarter les correspondances dont le plus long passage commun est plus court.") },
    { g: tr("Video scan", "Analyse vidéo"), k: "segment_hamming", label: tr("Segment similarity (hamming 0-16)", "Similarité des segments (distance de Hamming de 0 à 16)"), type: "int", min: 0, max: 16,
      help: tr("lower = stricter frame matching, fewer coincidences", "Une valeur basse réduit les coïncidences.") },
    { g: tr("Match thresholds (0-1)", "Seuils de correspondance (0 à 1)"), k: "dup_min_coverage", label: tr("Duplicate: min coverage", "Doublon · couverture minimale"), type: "number", min: 0, max: 1, step: 0.01 },
    { g: tr("Match thresholds (0-1)", "Seuils de correspondance (0 à 1)"), k: "part_min_coverage", label: tr("Part: min contiguous coverage", "Extrait · couverture continue minimale"), type: "number", min: 0, max: 1, step: 0.01 },
    { g: tr("Match thresholds (0-1)", "Seuils de correspondance (0 à 1)"), k: "cut_min_coverage", label: tr("Cut/Montage: min total coverage", "Montage · couverture totale minimale"), type: "number", min: 0, max: 1, step: 0.01 },
    { g: tr("Performance limits", "Limites de traitement"), k: "min_candidate_segs", label: tr("Min shared segments to shortlist", "Segments communs requis pour la présélection"), type: "int", min: 1, max: 100 },
    { g: tr("Performance limits", "Limites de traitement"), k: "top_k_candidates", label: tr("Candidates per scene (top-K)", "Candidats par scène"), type: "int", min: 1, max: 1000 },
    { g: tr("Performance limits", "Limites de traitement"), k: "max_candidate_pairs", label: tr("Max candidate pairs", "Nombre maximal de paires candidates"), type: "int", min: 100, max: 10000000 },
    { g: tr("Performance limits", "Limites de traitement"), k: "max_deep_scenes", label: tr("Hybrid: max deep scenes", "Hybride · maximum de scènes à décoder"), type: "int", min: 1, max: 100000 },
    { g: tr("Performance limits", "Limites de traitement"), k: "max_deep_pairs", label: tr("Hybrid: max deep pairs", "Hybride · maximum de paires entre modes"), type: "int", min: 1, max: 1000000 },
    { g: tr("Performance limits", "Limites de traitement"), k: "max_deep_seconds", label: tr("Hybrid: deep time budget (s, 0 = unlimited)", "Hybride · durée limite (s, 0 pour illimité)"), type: "int", min: 0, max: 86400 },
  ];

  // Navbar display preference. Resolution order: per-browser localStorage
  // override > server-wide `nav_display` plugin setting (Settings > Plugins)
  // > "both". Read on every navbar render so a change applies on the next
  // navigation/reload.
  const NAV_PREF_KEY = "pdc_nav_display";
  const NAV_PREFS = () => [
    ["both", tr("Menu entry + right-side icon", "Entrée du menu et icône à droite")],
    ["menu", tr("Menu entry only (icon + name)", "Menu uniquement (icône et nom)")],
    ["icon", tr("Right-side icon only", "Icône à droite uniquement")],
  ];
  const isNavPref = (v) => NAV_PREFS().some((p) => p[0] === v);
  let navPrefServer = null;
  const navListeners = new Set();
  const refreshNav = () => navListeners.forEach(update => update());
  try {
    window.fetch("/graphql", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: "{ configuration { plugins interface { language } } }" }),
    }).then((r) => r.json()).then((j) => {
      const stash = j && j.data && j.data.configuration && j.data.configuration.interface;
      if (!chosen && stash && /^fr\b/i.test(stash.language || "")) { language = "fr"; if (onLanguage) onLanguage(language); }
      const p = j && j.data && j.data.configuration && j.data.configuration.plugins;
      const v = p && p[PLUGIN_ID] && p[PLUGIN_ID].nav_display;
      if (typeof v === "string" && isNavPref(v.trim().toLowerCase())) {
        navPrefServer = v.trim().toLowerCase();
        refreshNav();
      }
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
    refreshNav();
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
  const fmtDate = (ms) => ms ? new Date(ms).toLocaleDateString(locale()) : "";

  const sThumb = (id, meta) =>
    e("a", { href: `/scenes/${id}`, target: "_blank", rel: "noreferrer" },
      e("img", { className: "pdc-thumb-sm", loading: "lazy", src: `/scene/${id}/screenshot`,
        alt: (meta && meta.title) || tr(`Scene ${id}`, `Scène ${id}`) }));
  const iThumb = (id, meta) =>
    e("a", { href: `/images/${id}`, target: "_blank", rel: "noreferrer" },
      e("img", { className: "pdc-thumb-sm", loading: "lazy", src: `/image/${id}/thumbnail`,
        alt: (meta && meta.title) || `Image ${id}` }));
  const sLink = (id, meta) =>
    e("a", { href: `/scenes/${id}`, target: "_blank", rel: "noreferrer", className: "pdc-title",
      title: (meta && (meta.title || meta.path)) || tr(`Scene ${id}`, `Scène ${id}`) },
      (meta && (meta.title || basename(meta.path))) || tr(`Scene ${id}`, `Scène ${id}`));
  const iLink = (id, meta) =>
    e("a", { href: `/images/${id}`, target: "_blank", rel: "noreferrer", className: "pdc-title",
      title: (meta && meta.title) || `Image ${id}` },
      (meta && meta.title) || `Image ${id}`);

  // ---- video cluster card ------------------------------------------------- //
  // Auto modes (Longest/Newest/Oldest): the keeper sits in the header, cannot
  // be selected, and each row has a Keep override button. Manual mode: NO
  // protected keeper - every file (the longest included) is a selectable row.
  const bytes = n => n >= 1073741824 ? (n / 1073741824).toFixed(2) + tr(" GiB", " Gio") : (n / 1048576).toFixed(1) + tr(" MiB", " Mio");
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
    return (count ? "≈ " + bytes(total) : tr("Size unknown", "Taille inconnue")) + (missing ? tr(" · incomplete", " · estimation partielle") : "");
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
      e("input",{type:"number",min:0,max,step,value:filters[key],placeholder:tr("Any", "Sans limite"),
        onChange:ev=>update({...filters,[key]:ev.target.value===""?"":String(Math.min(max,Math.max(0,Number(ev.target.value))))})}));
    return e("section",{className:"pdc-filters"},
      field("confidence",tr("Min match %", "Similarité min. (%)"),100,1),field("minutes",tr("Min minutes", "Minutes min."),999999,.1),field("maxMinutes",tr("Max minutes", "Minutes max."),999999,.1),
      field("size",tr("Min GiB", "Gio min."),999999,.01),field("maxSize",tr("Max GiB", "Gio max."),999999,.01),
      e("label",null,tr("Min resolution", "Résolution min."),e("select",{value:filters.resolution,onChange:ev=>update({...filters,resolution:ev.target.value})},
        e("option",{value:""},tr("Any", "Toutes")),[480,720,1080,1440,2160,4320].map(n=>e("option",{key:n,value:n},n+"p")))),
      e("label",null,tr("Savings", "Espace récupérable"),e("select",{disabled:manual,value:manual?"default":filters.sort,onChange:ev=>update({...filters,sort:ev.target.value})},
        e("option",{value:"default"},tr("Group order", "Ordre des groupes")),e("option",{value:"desc"},tr("Largest first", "Du plus grand au plus petit")),e("option",{value:"asc"},tr("Smallest first", "Du plus petit au plus grand")))),
      e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>update(defaultFilters)},tr("Reset filters", "Réinitialiser les filtres")),
      e("small",null,count+" / "+total+tr(" groups · Filters keep the entire group when one matching video meets the criteria.", " groupes · Le groupe entier reste visible si une vidéo répond aux critères.")));
  }

  function ReviewDialog({title,close,children}) {
    const ref=React.useRef(null);
    React.useEffect(()=>{ref.current.showModal();},[]);
    return e("dialog",{ref,className:"pdc-review",onCancel:close,"aria-label":title},
      e("div",{className:"pdc-vhead"},e("strong",null,title),e(Button,{size:"sm",variant:"outline-light",onClick:close},tr("Close", "Fermer"))),children);
  }
  const fieldLabels = () => ({title:tr("Title", "Titre"),date:"Date",details:tr("Details", "Description"),rating100:tr("Rating / 100", "Note sur 100"),studio_id:"Studio",tag_ids:tr("Tags", "Étiquettes"),performer_ids:tr("Performers", "Artistes"),urls:tr("URLs", "URL")});
  const valueText=v=>Array.isArray(v)?v.join(", ")||"—":v??"—";
  // One line for each reason, never one for each media.
  function failureText(failed, media) {
    const image=media==="image", groups=new Map();
    for(const f of failed){
      const key=f.code||f.error;
      groups.set(key,[...(groups.get(key)||[]),f]);
    }
    const why={
      archive:tr("inside an archive, which the plugin never changes. Remove the match in Stash if you want to.","dans une archive zip, que le plugin ne modifie jamais. Vous pouvez laisser ces doublons en place."),
      different:tr("their files are not identical. Check them in Stash.","leurs fichiers ne sont pas identiques entre eux. Vérifiez dans Stash."),
      shared:tr("a file also belongs to the kept copy.","un de leurs fichiers appartient aussi à la copie conservée."),
      no_copy:tr("no kept copy was found on disk.","aucune copie conservée n’a été trouvée sur le disque."),
      missing:tr("a file is missing from the disk. Clean the library in Stash.","un fichier manque sur le disque. Lancez un nettoyage dans Stash."),
      changed:tr("a file changed since the scan. Scan again.","un fichier a changé depuis l’analyse. Relancez l’analyse."),
      no_file:tr("no file found in Stash.","aucun fichier trouvé dans Stash."),
    };
    return [...groups].map(([key,list])=>{
      const n=list.length, what=image?tr("image","image"):tr("video","vidéo");
      const ids=n>5?"":" ("+list.map(f=>"#"+(f.scene_id||f.image_id)).join(", ")+")";
      return n+" "+what+(n>1?"s":"")+ids+tr(" not deleted: ",n>1?" non supprimées : ":" non supprimée : ")+(why[key]||key);
    }).join(" · ");
  }
  const fileList = paths => paths.length>1 && e("div",{className:"pdc-files"},
    e("strong",null,paths.length+tr(" identical files, all removed:"," fichiers identiques, tous retirés :")),
    ...paths.map(p=>e("div",{key:p},p)));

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
      if(!keep)return tr("Manual mode · No protected copy", "Mode manuel · Aucune copie protégée");
      const a=info[id],b=info[keep];
      if(!a||!b)return tr("Metadata not verified", "Métadonnées non vérifiées");
      const diff=["title","details","date","rating100"].filter(k=>a[k]!=null&&a[k]!==""&&a[k]!==b[k]);
      if(a.studio&&a.studio.id!==b.studio?.id)diff.push("studio");
      for(const k of ["tags","performers","urls"])
        if((a[k]||[]).some(x=>!(b[k]||[]).some(y=>(x.id??x)===(y.id??y))))diff.push(k);
      return diff.length?tr("Missing or different on kept copy: ", "Données absentes ou différentes sur la copie conservée : ")+diff.map(k=>fieldLabels()[({studio:"studio_id",tags:"tag_ids",performers:"performer_ids"})[k]||k]||k).join(", "):"";
    };
    return e(ReviewDialog,{title:trash?tr("Move to temporary trash", "Déplacer vers la corbeille temporaire"):tr("Review permanent deletion", "Vérifier la suppression définitive"),close},
      e("p",null,trash?tr("Files stay in DupChecker trash until scheduled expiry or manual emptying. Stash entries and metadata are removed. Restore returns files only.", "Les fichiers restent dans la corbeille de DupChecker jusqu’à la purge programmée ou manuelle. Les fiches et métadonnées Stash seront supprimées. Seuls les fichiers pourront être restaurés."):tr("Checked scenes and their files will be permanently deleted from disk. Metadata is not transferred.", "Les scènes cochées et leurs fichiers seront définitivement supprimés du disque. Les métadonnées ne seront pas transférées.")),
      rows.map(row=>e("div",{className:"pdc-removal",key:row.id},
        e("input",{type:"checkbox","aria-label":tr("Delete #", "Supprimer #")+row.id,checked:checked.has(row.id),onChange:()=>{
          const n=new Set(checked); n.has(row.id)?n.delete(row.id):n.add(row.id);setChecked(n);
        }}),sThumb(row.id,row.meta),
        e("div",null,e("strong",null,"#"+row.id+" · "+estimate([row.id],quality)),
          fileList((quality[row.id]?.files||[]).map(f=>f.path).filter(Boolean)) ||
            e("div",null,row.meta?.path||row.meta?.title||tr("Path unavailable", "Chemin indisponible")),
          row.keep && e("div",{className:"text-success"},tr("Keep #", "Conserver #")+row.keep+" · "+row.keptName),
          e("div",{className:"text-warning"},warning(row))))),
      e("div",{className:"pdc-vhead pdc-confirm"},
        e("strong",null,checked.size+tr(" selected · ", " dans la sélection · ")+estimate([...checked],quality)),
        e(Button,{variant:"danger",disabled:locked||!checked.size,onClick:()=>submit([...checked])},(trash?tr("Move to trash (", "Mettre à la corbeille ("):tr("Delete permanently (", "Supprimer définitivement ("))+checked.size+")")));
  }

  function MergeDialog({plan,close,apply,busy,error,blocked}) {
    const [fields,setFields]=React.useState([]);
    return e(ReviewDialog,{title:tr("Merge #", "Fusionner #")+plan.a+" → #"+plan.b,close},
      e("p",null,tr("Check only the changes you want. Lists keep existing entries. Files are never renamed.", "Cochez les modifications à appliquer. Les listes conservent les entrées existantes. Les fichiers gardent leur nom.")),
      !plan.changes.length && e("p",null,tr("No additional metadata available.", "Aucune métadonnée supplémentaire.")),
      plan.changes.length>0 && e("div",{className:"pdc-diff"},
        e("strong",null,tr("Field", "Champ")),e("strong",null,tr("Current", "Valeur actuelle")),e("strong",null,tr("Proposed", "Proposition")),
        plan.changes.map(x=>e(React.Fragment,{key:x.field},
          e("label",null,e("input",{type:"checkbox",checked:fields.includes(x.field),onChange:ev=>setFields(ev.target.checked?[...fields,x.field]:fields.filter(k=>k!==x.field))})," ",fieldLabels()[x.field]),
          e("span",null,valueText(x.before)),e("span",null,valueText(x.after))))),
      blocked && e("p",null,tr("Preview only · Changes are disabled in the sample and during scans.", "Aperçu seul · Modifications désactivées sur l’échantillon et pendant l’analyse.")),
      error && e("p",{role:"alert"},error),
      e(Button,{disabled:blocked||busy||!fields.length,onClick:()=>apply(fields)},tr("Apply selected (", "Appliquer la sélection (")+fields.length+")"));
  }
  function HistoryDialog({data,close,restore,next,busy,locked}) {
    const labels={trash_file:tr("File moved to trash", "Fichier mis à la corbeille"),ignore_media:tr("Media ignored", "Média ignoré"),restore_media:tr("Media restored", "Média réintégré"),keep:tr("Keep picked", "Copie choisie"),ignore:tr("Ignored", "Paire ignorée"),restore:tr("Restored", "Paire rétablie"),merge:tr("Merged", "Fusion effectuée"),delete_file:tr("File deleted", "Fichier supprimé"),remove_scene:tr("Scene removed", "Scène retirée")};
    return e(ReviewDialog,{title:tr("Review history", "Historique du tri"),close},
      e("h5",null,tr("Ignored pairs · ", "Paires ignorées · ")+data.ignored.length),
      data.ignored.map(([a,b])=>e("div",{className:"pdc-event",key:a+"-"+b},
        e("span",null,"#"+a+" ↔ #"+b),e(Button,{size:"sm",disabled:busy||locked,onClick:()=>restore(a,b)},tr("Restore", "Rétablir")))),
      e("h5",null,tr("Decisions", "Décisions")),
      !data.events.length && e("p",null,tr("No decisions recorded yet.", "Aucune décision enregistrée.")),
      data.events.map(ev=>e("div",{key:ev.id,className:"pdc-event"},
        e("time",null,new Date(ev.at*1000).toLocaleString(locale())),
        e("span",null,labels[ev.kind]||ev.kind," #"+ev.a,ev.b!=null?" → #"+ev.b:"",ev.fields.length?" · "+ev.fields.map(k=>fieldLabels()[k]||k).join(", "):""))),
      data.more && e(Button,{onClick:()=>next(data.events[data.events.length-1].id),disabled:busy},tr("Older decisions", "Décisions plus anciennes")));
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
    return e("div",{className:"pdc-quality"},badge("pixels",tr("Most pixels", "Plus de pixels")),badge("br",tr("Highest bitrate", "Débit le plus élevé")),badge("duration",tr("Longest", "La plus longue")));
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
      options.push({ids,runs,label:tr(edge.level,LEVELS()[edge.level]?.label||edge.level)});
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
          triples.set(key,{ids,runs,label:tr("3 videos · estimated", "3 vidéos · estimation")});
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
        if(token===epoch.current){pause();setError(tr("Playback failed. Open the sources in Stash.", "Échec de lecture. Ouvrez les sources dans Stash."));}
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
    return e("dialog",{className:"pdc-compare",ref:dialog,onCancel:close,onKeyDown:keys,"aria-label":tr("Compare videos", "Comparer les vidéos")},
      e("div",{className:"pdc-vhead"},
        e("select",{"aria-label":tr("Pair", "Paire"),value:pair,onChange:ev=>changePair(+ev.target.value)},
          options.map((o,i)=>e("option",{key:i,value:i},o.ids.map(id=>"#"+id).join(" ↔ ")+" · "+o.label))),
        e("select",{"aria-label":"Passage",value:part,onChange:ev=>passage(+ev.target.value)},
          runs.map((x,i)=>e("option",{key:i,value:i},"Passage "+(i+1)+" · "+x.start.map(fmtTime).join(" / ")))),
        triple>=0&&e(Button,{size:"sm",onClick:()=>changePair(ids.length===3?0:triple)},ids.length===3?tr("Back to pair", "Revenir à deux vidéos"):tr("Compare three", "Comparer les trois")),
        e(Button,{onClick:close},tr("Close", "Fermer"))),
      ids.length===3 && e("p",null,tr("Estimated alignment using overlapping matches on #", "Alignement estimé à partir des passages communs de la scène #")+ids[0]+tr(". Check visually.", ". Vérifiez visuellement.")),
      run.uneven && e("p",null,tr("Different matched lengths. Playback limited to the shorter range.", "Les passages ont des durées différentes. Lecture limitée au plus court.")),
      e("div",{className:"pdc-players"+(ids.length===3?" pdc-three":"")},ids.map((id,i)=>e("div",{key:pair+"-"+id},
        e("video",{ref:v=>{videos.current[i]=v;},src:"/scene/"+id+"/stream",muted:!!i,playsInline:true,preload:"metadata",
          onLoadedMetadata:()=>setReady(v=>v|(1<<i)),onEnded:pause,
          onError:()=>{pause();setError(tr("Stream unavailable. Open the sources in Stash.", "Flux indisponible. Ouvrez les sources dans Stash."));}}),
        e("a",{href:"/scenes/"+id,target:"_blank",rel:"noreferrer"},"#"+id+" · "+fmtTime(run.start[i]+pos))))),
      e("div",{className:"pdc-tracks"},ids.map((id,i)=>{
        const duration=items.find(m=>m.scene_id===id)?.meta?.duration||Math.max(...runs.map(x=>x.start[i]+x.span),1);
        const pct=t=>Math.min(100,100*t/duration)+"%";
        return e("div",{className:"pdc-track",key:id},e("span",null,"#"+id),
          e("div",{className:"pdc-rail"},runs.map((x,n)=>e("button",{key:n,type:"button",
            title:"Passage "+(n+1)+" · "+fmtTime(x.start[i])+" – "+fmtTime(x.start[i]+x.span),
            "aria-label":tr("Scene ", "Scène ")+id+" passage "+(n+1),"aria-pressed":n===part,
            style:{left:pct(x.start[i]),width:pct(x.span)},onClick:()=>passage(n)})),
            e("i",{style:{left:pct(run.start[i]+pos)}})),e("span",null,fmtTime(duration)));
      })),
      error&&e("p",{role:"alert"},error),
      e("div",{className:"pdc-vhead"},
        e(Button,{disabled:!loaded||!!error,onClick:playing?pause:play},tr((playing?"Pause ":"Play ")+(ids.length===3?"all":"both"),playing?"Tout mettre en pause":"Tout lire")),
        e("input",{type:"range","aria-label":tr("Shared position", "Position commune"),min:0,max:span,step:.05,value:pos,disabled:!loaded,style:{flex:1},onChange:ev=>seek(+ev.target.value)}),
        fmtTime(pos)+" / "+fmtTime(span)),
      e("small",null,tr("Choose a colored passage · Space play/pause · ← → 5 s · Esc close", "Choisissez un passage coloré · Espace lecture/pause · ← → 5 s · Échap fermer")));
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
    let reason=tr("Longest by more than the tolerance", "Durée supérieure à la marge de tolérance");
    if(next){
      if(pixels(top)>pixels(next))reason=tr("Similar length · most pixels", "Durée similaire · plus de pixels");
      else if(bitrate(next)&&bitrate(top)>bitrate(next))reason=tr("Similar length and resolution · highest bitrate", "Durée et résolution similaires · débit supérieur");
      else return null;
    }
    return {id:top.scene_id,reason};
  }

  function SampleRemoval({ids,groups,quality,close,simulate}) {
    const byId=new Map(groups.flatMap(membersOf).map(m=>[m.scene_id,m]));
    return e(ReviewDialog,{title:tr("Simulate removal", "Simuler la suppression"),close},
      e("p",null,tr("Test only. No scene, file or metadata will be changed. The simulated removal lasts until you undo it or reload.", "Test uniquement. Aucun fichier, aucune scène ni métadonnée ne sera modifié. Annulez ou rechargez pour rétablir la liste.")),
      ids.map(id=>e("div",{key:id,className:"pdc-event"},e("span",null,"#"+id+" · ",sLink(id,byId.get(id)?.meta)),estimate([id],quality))),
      e("p",null,tr("Estimated size · ", "Taille estimée · ")+estimate(ids,quality)),
      e(Button,{onClick:simulate},tr("Simulate ", "Simuler ")+ids.length+tr(" removal", " suppression(s)")+(ids.length>1?"s":"")));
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
        e("strong",null,items.length+tr(" files · ", " fichiers · ")+edges.length+tr(" matched pairs", " paires correspondantes")),
        !manual && e("span",{title:tr("Logical sizes of non-kept files. Actual free space may differ.", "Taille logique des fichiers non conservés. L’espace réellement libéré peut différer.")},
          tr("Potential savings ", "Gain potentiel ") + estimate(rows.map(m=>m.scene_id),quality)),
        e(Button,{size:"sm",className:"pdc-open-compare",disabled:!edges.length,onClick:()=>setCompare(edges)},tr("Compare", "Comparer")),
        !sampleMode && e(Button,{size:"sm",variant:"outline-warning",disabled:locked,onClick:()=>onBlock(items.map(x=>x.scene_id))},tr("Ignore group", "Ignorer le groupe")),
        !sampleMode && !manual && e(Button,{size:"sm",variant:"outline-danger",disabled:locked,onClick:()=>onRemove(rows.map(x=>x.scene_id))},tr("Delete ", "Supprimer ")+rows.length+tr(" duplicate", " doublon")+(rows.length===1?"":"s")),
        e(Form.Check,{type:"checkbox",disabled:locked,checked:all,label:tr("Select all", "Tout sélectionner"),onChange:()=>onAll(cluster,!all,keeperId)})),
      tip && e("div",{className:"pdc-tip"},
        e("span",null,tr("Suggested #", "Suggestion #")+tip.id+" · "+tip.reason),
        !manual && tip.id!==keeperId && e(Button,{size:"sm",disabled:locked||busy,onClick:()=>onSetKeeper(parent.scene_id,tip.id)},tr("Keep suggestion", "Conserver la suggestion"))),
      e("details",{className:"pdc-pairlist"},
        e("summary",null,tr("Ignore a match · Choose a pair", "Ignorer une correspondance · Choisir une paire")),
        (cluster.edges||[]).map(edge=>e("div",{key:edge.a+"-"+edge.b,className:"pdc-event"},
          e("span",null,"#"+edge.a+" ↔ #"+edge.b+" · "+tr(edge.level,LEVELS()[edge.level]?.label||edge.level),edge.confidence!=null?" · "+Math.round(edge.confidence*100)+"%":""),
          e(Button,{variant:"outline-warning",size:"sm",disabled:locked||busy,onClick:()=>onIgnore(edge.a,edge.b)},tr("Ignore pair", "Ignorer la paire"))))),
      compare && e(Compare,{edges:compare,items,close:()=>setCompare(null)}),
      e("div",{className:"pdc-grid"},items.map(m=>{
        const id=m.scene_id, keep=id===keeperId, q=quality[id], meta=m.meta||{};
        const match=m.level ? LEVELS()[m.level].label + " · " + Math.round(100*m.confidence)+"%" : tr("Longest", "La plus longue");
        return e("article",{className:"pdc-tile"+(keep?" is-keep":selected.has(id)?" is-picked":""),key:id},
          e("div",{className:"pdc-tag"},keep?keepLabel:match),
          sThumb(id,meta),sLink(id,meta),e("small",null,"#"+id),
          e(QualityRow,{items,quality,id}),
          e("div",null,[meta.duration?fmtTime(meta.duration):null,qLabel(q),q&&q.br?(q.br/1e6).toFixed(1)+tr(" Mbps", " Mbit/s"):null].filter(Boolean).join(" · ")),
          e("div",null,estimate([id],quality),dates[id]?" · "+fmtDate(dates[id]):""),
          e("div",null,keep?match:m.coverage_b!=null?Math.round(m.coverage_b*100)+tr("% matched", "% de similarité"):tr("Reference", "Référence")),
          e("div",{className:"pdc-vhead"},
            !manual && e(Button,{size:"sm",className:"pdc-pick",variant:keep?"success":"outline-success",disabled:locked||keep,onClick:()=>onSetKeeper(parent.scene_id,id)},keep?tr("Kept", "Conservée"):tr("Keep", "Conserver")),
            !manual && e(Button,{size:"sm",variant:"outline-info",title:tr("Preview selected fields without renaming", "Vérifier les champs sans renommer le fichier"),disabled:keep||busy,onClick:()=>onTransfer(id,keeperId)},tr("Merge", "Fusionner")),
            !sampleMode && e(Button,{size:"sm",variant:"outline-warning",disabled:locked,title:tr("Hide only current matches for this video. Restore pairs in History.", "Masquer uniquement les correspondances actuelles de cette vidéo. Rétablir les paires dans l’historique."),onClick:()=>onLocalIgnore(cluster,id)},tr("Ignore in this group", "Ignorer dans ce groupe")),
            e(Form.Check,{type:"checkbox",label:tr("Select", "Sélectionner"),disabled:locked||keep,checked:!keep&&selected.has(id),onChange:()=>onToggle(id)})),
          !sampleMode && e("div",{className:"pdc-danger"},
            e(Button,{size:"sm",variant:"outline-danger",disabled:locked||keep,onClick:()=>onRemove([id])},tr("Delete file", "Supprimer le fichier"))));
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
                      onChange: () => onToggle(it.id), className: "pdc-check", title: tr("select for delete", "Sélectionner pour suppression") }),
                    manual ? null : e(Button, { size: "sm", variant: "outline-success", className: "pdc-keepbtn",
                      onClick: () => onSetKeeper(ckey, it.id), title: tr("keep this one instead", "Conserver cette image à la place") }, tr("Keep", "Conserver"))),
              it.d === 0 ? e(Badge, { variant: "danger", bg: "danger", title: tr("identical phash", "Empreinte identique") }, "exact") : null,
              e("span", { className: "pdc-px" }, px(it.meta))));
        })),
      e("div", { className: "pdc-cluster-foot" },
        manual
          ? e("span", { className: "pdc-count" }, tr(`${items.length} files - free selection`, `${items.length} fichiers · sélection libre`))
          : e(React.Fragment, null,
              e("span", { className: "pdc-count" }, tr(`${dupCount} duplicate${dupCount === 1 ? "" : "s"} - keeping #${keeper}`, `${dupCount} doublon${dupCount===1?"":"s"} · conserver #${keeper}`)),
              e(Button, { size: "sm", variant: "danger", disabled: busy, onClick: () => onDeleteCluster(ckey) },
                tr(`Delete ${dupCount} dup${dupCount === 1 ? "" : "s"}`, `Supprimer ${dupCount} doublon${dupCount===1?"":"s"}`)))));
  };

  // ---- main page --------------------------------------------------------- //
  const PartialDupPage = () => {
    const [lang,setLang] = React.useState(language);
    React.useEffect(()=>{ onLanguage=setLang; setLang(language); return ()=>{onLanguage=null;}; },[]);
    const changeLanguage = ev => {
      chosen = ev.target.value;
      language = ev.target.value==="fr" ? "fr" : "en";
      try { window.localStorage.setItem(LANG_KEY,language); } catch {}
      setLang(language);
    };
    const client = useApolloClient();
    const [media, setMedia] = React.useState("video");   // 'video' | 'image'
    const [vClusters, setVClusters] = React.useState([]);
    const [iClusters, setIClusters] = React.useState([]);
    const [iLoaded, setILoaded] = React.useState(false);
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
    const [daysInput,setDaysInput]=React.useState("");
    const [clock,setClock]=React.useState(0);
    React.useEffect(()=>{
      if(!bin)return;
      const start=Date.now();
      const tick=()=>setClock(bin.server_time+(Date.now()-start)/1000);
      tick();
      const timer=setInterval(tick,60000);
      return ()=>clearInterval(timer);
    },[bin]);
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
    const [cfgMsg, setCfgMsg] = React.useState(null);  // transient tr("Saved", "Enregistré") note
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
        const mode = IMATCH_MODES().find((m) => m.key === mk);
        const args = mode && mode.md != null ? { max_distance: mode.md } : {};
        const r = await run("image_clusters", args);
        if (!aliveRef.current) return;
        setIClusters((r && r.clusters) || []);
        setISummary((r && r.summary) || null);
        setILoaded(true);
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
      let prev = false, prevImage = false, revision = null;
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
            }
            if (aliveRef.current && mediaRef.current === "video") setJobId(null);  // job finished/stopped - stop tracking it
          }
          const imageRunning = !!(s && s.image && s.image.running);
          if (prevImage && !imageRunning) {
            await loadImage();
            if (aliveRef.current && mediaRef.current === "image") setJobId(null);
          }
          prevImage = imageRunning;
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
        // Behind a video scan the task would wait in Stash's queue: start the
        // image scan on its own instead.
        if (media === "image" && status && status.running) {
          await run("scan_images");
          setStatus(await run("scan_status"));
          return;
        }
        const name = TASK_NAME[media === "image" ? "image" : "video"];
        const resp = await client.mutate({ mutation: RUN_TASK, variables: { id: PLUGIN_ID, name } });
        const jid = resp && resp.data && resp.data.runPluginTask;
        setJobId(jid || null);
        setTimeout(() => run("scan_status").then(setStatus), 400);
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const cancelScan = async () => {
      if (!window.confirm(tr("Cancel the running scan? Progress made so far (indexed scenes/images) is kept.", "Annuler l’analyse en cours ? Les scènes et images déjà indexées seront conservées."))) return;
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
        if (!jid) { setErr(tr("Could not find the running job - cancel it from Stash's own Job Queue instead.", "Tâche introuvable. Annulez-la dans la file de tâches de Stash.")); return; }
        await client.mutate({ mutation: STOP_JOB, variables: { jobId: jid } });
        setJobId(null);
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const resetScan = async () => {
      setErr(null);
      setJobId(null);
      try { await run("reset", media === "image" ? { kind: "images" } : {}); setStatus(await run("scan_status")); } catch (ex) { setErr(ex.message || String(ex)); }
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
      for (const f of CFG_FIELDS()) {
        if (!(f.k in draft)) continue;
        let v = draft[f.k];
        if (f.type === "number") { v = parseFloat(v); if (isNaN(v)) continue; }
        else if (f.type === "int") { v = parseInt(v, 10); if (isNaN(v)) continue; }
        if (f.min != null && v < f.min) v = f.min;
        if (f.max != null && v > f.max) v = f.max;
        updates[f.k] = v;
      }
      if (!Object.keys(updates).length) { setCfgMsg(tr("Nothing to save", "Aucun changement")); return; }
      setErr(null);
      try {
        const c = await run("set_config", { config: updates });
        applyConfig(c); setDraft({});
        setCfgMsg(tr("Saved - applies to the next scan", "Enregistré pour la prochaine analyse"));
      } catch (ex) { setErr(ex.message || String(ex)); }
    };
    const resetSettings = async () => {
      if (!window.confirm(tr("Reset ALL plugin settings to their defaults?", "Rétablir TOUS les réglages par défaut du plugin ?"))) return;
      setErr(null);
      try {
        const c = await run("reset_config");
        applyConfig(c); setDraft({});
        setCfgMsg(tr("Defaults restored", "Réglages par défaut rétablis"));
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
      vKeepers[c.parent.scene_id] != null ? tr("KEEP - your pick", "À CONSERVER · votre choix")
        : keepMode === "NEWEST" ? tr("KEEP - newest", "À CONSERVER · plus récente")
        : keepMode === "OLDEST" ? tr("KEEP - oldest", "À CONSERVER · plus ancienne")
        : keepMode === "BEST" ? tr("KEEP - best quality", "À CONSERVER · meilleure qualité")
        : tr("KEEP - longest", "À CONSERVER · plus longue");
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
      if (!peers.length || !window.confirm(tr("Ignore #", "Ignorer #")+a+tr(" only in this group?\nCurrent matches: ", " uniquement dans ce groupe ?\nCorrespondances actuelles : ")+peers.map(id=>"#"+id).join(", ")+
        tr("\nNew matches are still allowed. Restore individual pairs in History. No files will be deleted.", "\nLes nouvelles correspondances resteront visibles. Rétablissez les paires dans l’historique. Aucun fichier ne sera supprimé."))) return;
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
      if (kind==="ignore" && !window.confirm(tr("Ignore this direct match (#", "Ignorer cette paire (#")+a+" ↔ #"+b+tr(") in future scans? Restore it from History. Other matching pairs may still link these videos.", ") lors des prochaines analyses ? Restauration possible depuis l’historique. D’autres paires peuvent encore relier ces vidéos."))) return;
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
      if(kind==="block"&&!window.confirm(tr("Ignore ", "Ignorer ")+ids.length+tr(" video(s) in all current and future matches? No files will be deleted. Restore from Ignored media.\n", " vidéo(s) pour toutes les correspondances actuelles et futures ? Aucun fichier ne sera supprimé. Restauration possible dans Médias ignorés.\n")+ids.map(id=>"#"+id).join(", ")))return;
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
    const newDays=/^\d{1,4}$/.test(daysInput)?Number(daysInput):-1;
    const dueText=x=>{
      if(!x.ready)return tr("Protected","Protégé");
      if(!bin.retention_days)return tr("No expiry","Sans expiration");
      const end=x.at+bin.retention_days*86400;
      const n=Math.ceil((end-(clock||bin.server_time))/86400);
      const label=n<=0?tr("Due at next check","Échu · prochaine vérification"):
        n+tr(n===1?" day left":" days left",n===1?" jour restant":" jours restants");
      return label+" · "+new Date(end*1000).toLocaleString(locale());
    };
    const trashAction = async (kind,key) => {
      if(busy) return;
      if(kind==="retention" && newDays>0 && (!bin.retention_days || newDays<bin.retention_days)){
        const due=bin.items.filter(x=>x.ready&&x.at+newDays*86400<=clock).length;
        if(!window.confirm(tr("Apply to existing files? Already due for permanent deletion: ","Appliquer aux fichiers existants ? Déjà éligibles à la suppression définitive : ")+due))return;
      }
      setBusy(true); setErr(null);
      try {
        const result=await run("trash",{kind,key,token:bin?.token,...(kind==="retention"?{days:newDays,previous:bin.retention_days}:{})});
        if(!result?.items) throw Error(tr("Unable to read trash. Refresh the page.","Impossible de lire la corbeille. Actualisez la page."));
        setDaysInput(String(result.retention_days));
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
        setRemoval(null);setErr(tr("Selection changed. Review the group again.", "La sélection a changé. Vérifiez à nouveau le groupe."));return;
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
        if (r && r.failed && r.failed.length) setErr(failureText(r.failed,"video"));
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
      if (r && r.failed && r.failed.length) setErr(failureText(r.failed,"image"));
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

    const scan = (media === "image" ? status && status.image : status) || {};
    const running = !!scan.running;
    const parked = !!scan.parked;
    const videoLocked = !!status?.running && !status.parked;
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

    const imagePaths=id=>iClusters.flatMap(membersOf).find(m=>m.image_id===id)?.meta?.files||[];
    const imageMany=(imageReview||[]).filter(id=>imagePaths(id).length>1);
    const imageFiles=(imageReview||[]).reduce((n,id)=>n+Math.max(1,imagePaths(id).length),0);
    // The files of one media are restored together: one line for them.
    const binRows=[...(bin?.items||[]).reduce((m,x)=>m.set(x.group||x.key,[...(m.get(x.group||x.key)||[]),x]),new Map()).values()];
    const canEdit=!busy&&!pending&&!videoLocked&&!showPreview;
    const reviewRows=media==="video"&&!sampleMode?clusters.flatMap(group=>{
      const keep=keeperOf(group), all=membersOf(group);
      const kept=all.find(m=>m.scene_id===keep)?.meta;
      return all.filter(m=>m.scene_id!==keep).map(m=>({group,id:m.scene_id,meta:m.meta,keep,keptName:kept?.title||kept?.path||""}));
    }):[];
    const picked=reviewRows.filter(x=>selected.has(x.id));
    const pickedIds=picked.map(x=>x.id);
    const removeButton=()=>e(Button,{size:"sm",variant:"danger",disabled:!canEdit||!picked.length,
      onClick:()=>setRemoval(picked)},tr("Delete selected (", "Supprimer la sélection (")+picked.length+")");
    const tabBtn = (k, l) => e(Button, { key: k, size: "sm",
      variant: tab === k ? "primary" : "outline-secondary", className: "pdc-tab",
      onClick: () => { setSelected(new Set()); setTab(k); setVisibleCount(CLUSTERS_PAGE_SIZE); } }, l);
    const mediaBtn = (k, l) => e(Button, { key: k, size: "sm",
      variant: media === k ? "primary" : "outline-light", onClick: () => switchMedia(k) }, l);

    const counts = (done, total) => (done || 0) + "/" + (total || 0);
    const step = scan.pause_pending && !scan.paused ? tr("Pausing after current operation","Pause après l’opération en cours") : {
      enumerating: tr("Reading scene list", "Lecture de la liste des scènes"),
      fallback: tr("FFmpeg fallback for scene ", "Décodage de secours par FFmpeg pour la scène ") + scan.current_scene,
      indexing: tr("Indexing ", "Indexation ") + counts(scan.scenes_done, scan.scenes_total),
      shortlisting: tr("Building candidates ", "Présélection ") + counts(scan.shortlist_done, scan.shortlist_total),
      matching: tr("Comparing pairs ", "Comparaison des paires ") + counts(scan.pairs_done, scan.pairs_total),
      confirming: tr("Deep confirmation ", "Confirmation vidéo ") + counts(scan.confirmed, scan.confirm_total),
      "img-starting": tr("Starting", "Démarrage"),
      "img-enumerate": tr("Reading image list", "Lecture de la liste des images"),
      "img-galleries": tr("Creating galleries", "Création des galeries"),
      "img-matching": tr("Comparing ", "Comparaison de ") + scan.images_total + " images",
    }[scan.phase] || scan.phase;
    const paused = running && scan.paused;
    const progress = paused
      ? e("span", { className:"pdc-paused", role:"status" },
          scan.external_pause ? tr("⏸ Paused outside Stash", "⏸ En pause hors de Stash") : tr("⏸ Paused", "⏸ En pause"), " · ", step,
          scan.confirm_total ? " (" + (100*(scan.confirmed||0)/scan.confirm_total).toFixed(1) + "%)" : "")
      : running
      ? e("span", { className: "pdc-status" }, e(Spinner, { animation: "border", size: "sm" }), " " + step)
      : scan.phase === "done"
        ? e("span", { className: "pdc-status" }, scan.scope === "images"
            ? (scan.image_dups || 0) + tr(" image pairs", " paires d’images") : (scan.groups || 0) + tr(" video matches", " correspondances vidéo") +
              (scan.confirmation_stop ? tr(" (deep confirmation limit reached)", " (limite de confirmation atteinte)") : ""))
        : scan.phase === "interrupted" ? tr("Interrupted. Start again to reuse indexed scenes.", "Analyse interrompue. Relancez-la pour réutiliser les scènes indexées.")
        : scan.phase === "error" ? e("span", { className: "pdc-error" }, scan.error)
        : null;

    const filterCount=Object.keys(defaultFilters).filter(k=>filters[k]!==defaultFilters[k]).length;
    const trashSwitch=()=>e("label",{className:"pdc-bin-pref"+(trash?"":" text-warning")},
        e("input",{type:"checkbox",checked:trash,disabled:busy||!cfg,onChange:toggleTrash}),
        trash?tr("Use temporary trash", "Utiliser la corbeille temporaire"):tr("Trash off · permanent deletion", "Corbeille désactivée · suppression définitive"));
    return e("div", { className: "pdc-page", lang },
      e("div", { className: "pdc-header" },
        e("h3", null, sampleMode ? "DupChecker · Test · 0.21.5" : "DupChecker"),
        sampleMode ? e("p", {className:"pdc-sub"}, tr("Test sample · Removal is simulated · Stash metadata is read-only · ", "Échantillon · Suppression simulée · Métadonnées Stash en lecture seule · "),
          e("a",{href:"/partial-duplicates"},tr("Back to main index", "Retour à l’index principal"))) :
        e("div",{className:"pdc-media"},mediaBtn("video",tr("Videos", "Vidéos")),mediaBtn("image","Images")),
        e("div",{className:"pdc-tools"},
          e("label",{className:"pdc-language"},tr("Language","Langue"),
            e("select",{value:lang,onChange:changeLanguage},
              e("option",{value:"en"},"English"),e("option",{value:"fr"},"Français"))),
          media==="video" && e(Button,{size:"sm",variant:"link",onClick:()=>openHistory()},tr("History", "Historique")),
          !sampleMode && media==="video" && e(Button,{size:"sm",variant:"link",disabled:busy,onClick:()=>mediaList()},tr("Ignored media", "Médias ignorés")),
          !sampleMode && e(Button,{size:"sm",variant:trash?"outline-light":"outline-warning",disabled:busy,onClick:()=>trashAction("list")},trash?tr("Trash", "Corbeille"):tr("Trash · off", "Corbeille · désactivée")),
          !sampleMode && e(Button,{size:"sm",variant:"outline-secondary",disabled:parked,onClick:()=>setShowSettings(v=>!v)}, tr("Settings", "Réglages")),
          !sampleMode && e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>setShowHelp(v=>!v)},showHelp?tr("Hide help", "Masquer l’aide"):tr("Help", "Aide")))),
      e("div", { className: "pdc-toolbar" },
        !sampleMode && !running && e(Button, { variant: "primary", size:"sm", onClick: startScan },
          media === "image" ? tr("Scan images", "Analyser les images") : tr("Scan videos", "Analyser les vidéos")),
        media === "video" && !running && e(Button,{disabled:pending||busy,onClick:()=>control("reconfirm")},tr("Confirm only", "Confirmer uniquement")),
        media === "video" && !running && scan.reconfirm && ["interrupted","error"].includes(scan.phase) &&
          e(Button,{disabled:pending,onClick:()=>control("reconfirm",{resume:true})},tr("Resume checkpoint", "Reprendre au point enregistré")),
        parked && e(Button,{variant:"success",disabled:pending||busy||selected.size>0,title:tr("Clear selections or finish review before resuming", "Videz la sélection ou terminez le tri avant de reprendre"),onClick:()=>control("reconfirm",{resume:true})},scan.full_scan && scan.phase!=="confirming"?tr("Resume scan", "Reprendre l’analyse"):tr("Resume confirmation", "Reprendre la confirmation")),
        running && !scan.external_pause && scan.scope === "video" && scan.worker_alive && e(Button,{disabled:pending,
          onClick:()=>control("pause_video",{paused:!scan.pause_pending})},scan.pause_pending?tr("Resume", "Reprendre"):"Pause"),
        running && !parked && media==="video" && scan.preview_revision>0 && e(Button,{onClick:()=>setLive(!live)},
          live?tr("Back to saved groups", "Retour aux groupes enregistrés"):tr("Preview · ", "Aperçu · ")+preview.length+tr(" groups", " groupes")),
        progress,
        running && jobId && !paused && !scan.reconfirm ? e(Button, { size: "sm", variant: "outline-danger", onClick: cancelScan,
          title: tr("Stops the job in Stash's own Job Queue (same as cancelling it from there)", "Arrête la tâche dans la file de Stash") },
          tr("Cancel scan", "Annuler l’analyse")) : null,
        (!parked && running && scan.worker_alive === false)
          ? e(Button, { size: "sm", variant: "warning", onClick: resetScan }, tr("Reset stuck scan", "Réinitialiser l’analyse bloquée")) : null,
        videoLocked && media==="video" && !showPreview && e("small",{className:"pdc-locked"},scan.pause_pending?tr("Pausing. Actions on the files come back in a moment.", "Mise en pause. Les actions sur les fichiers reviennent dans un instant."):tr("Pause the scan to delete, merge or ignore videos.", "Mettez l’analyse en pause pour supprimer, fusionner ou ignorer des vidéos.")),
        parked && e("small",null,selected.size?tr("Clear or review your selection to resume.", "Videz ou vérifiez la sélection pour reprendre."):scan.error?tr("Saved · ", "Enregistré · ")+scan.error:scan.full_scan?tr("Checkpoint saved · Stash queue released", "Progression enregistrée · File Stash libérée"):tr("Checkpoint saved", "Progression enregistrée"))),
      running && scan.decode && e(DecodeProgress,{data:scan.decode}),
      running && (scan.decode?.threads>0 || scan.decode?.backend==="remote") && e("small",{className:"pdc-status"},
        ({remote:tr("Remote GPU · NVDEC","GPU distant · NVDEC"),vaapi:"GPU · VAAPI",cuda:"GPU · CUDA","cpu-fallback":tr("CPU fallback","Retour au CPU")})[scan.decode.backend] ||
          ("CPU · "+scan.decode.threads+tr(" decoder thread(s)"," fil(s) de décodage")),
        scan.decode.parallel ? tr(" · parallel pair"," · paire en parallèle") : "",
        scan.decode.speed ? " · "+scan.decode.speed+"×" : ""),
      running && scan.phase==="confirming" && scan.pending_files>0 && e("div",{className:"pdc-status"},
        scan.pending_files+tr(" files left to decode · "," fichiers à décoder · ")+
        (scan.eta_seconds==null ? tr("Estimating…","Estimation en cours…") :
         tr("Estimated decoding time left ≈ ","Temps de décodage restant ≈ ")+
         (scan.eta_seconds>=86400 ? Math.floor(scan.eta_seconds/86400)+tr("d "," j ") : "")+
         Math.floor(scan.eta_seconds%86400/3600)+" h "+Math.floor(scan.eta_seconds%3600/60)+" min "+scan.eta_seconds%60+" s")) ,
      simulate && e(SampleRemoval,{ids:simulate,groups:vClusters,quality,close:()=>setSimulate(null),simulate:()=>{
        setHidden(new Set([...hidden,...simulate]));setSimulate(null);setSelected(new Set());setVKeepers({});
      }}),
      bin && e(ReviewDialog,{title:tr("Temporary trash · ", "Corbeille temporaire · ")+bin.items.length+tr(" files", " fichiers"),close:()=>setBin(null)},
        trashSwitch(),
        e("div",{className:"pdc-event"},
          e("label",null,tr("Automatic purge after (days)","Purge automatique après (jours)"),
            e("input",{className:"form-control form-control-sm",type:"number",min:0,max:3650,step:1,value:daysInput,disabled:busy,onChange:ev=>setDaysInput(ev.target.value)})),
          e(Button,{size:"sm",disabled:busy||newDays<0||newDays>3650||newDays===bin.retention_days,onClick:()=>trashAction("retention")},tr("Save","Enregistrer"))),
        e("p",null,tr("0 disables automatic purge. Expiry starts when a file enters trash and applies to existing files. Schedule pdc_retention.py on the server to purge expired files.","0 désactive la purge automatique. Le délai court depuis la mise en corbeille et concerne aussi les fichiers existants. Planifiez pdc_retention.py sur le serveur pour lancer la purge.")),
        videoLocked && e("p",null,tr("Restore and empty are available when the scan finishes or saves a checkpoint.", "Vous pourrez restaurer ou vider la corbeille à la fin de l’analyse ou après enregistrement de la pause.")),
        e("p",null,bin.items.length?tr("Restore puts the file back at its original path. Rescan in Stash to import it again. Original metadata is not restored.", "La restauration remet le fichier à son emplacement initial. Relancez une analyse dans Stash pour le réimporter. Les métadonnées d’origine ne sont pas restaurées."):tr("Trash is empty.", "La corbeille est vide.")),
        binRows.map(files=>[files[0],files]).map(([x,files])=>e("div",{className:"pdc-event",key:x.key},
          e("div",{style:{overflowWrap:"anywhere"}},e("strong",null,x.kind+" #"+x.id+" · "+bytes(files.reduce((n,f)=>n+f.size,0))+" · "+new Date(x.at*1000).toLocaleString(locale())),
            e("div",{className:"pdc-expiry text-info"},dueText(x)),
            ...files.map(f=>e("div",{key:f.key},f.path)),files.some(f=>!f.ready)&&e("span",{className:"text-warning"},tr("Unconfirmed file · check before restoring", "Fichier non confirmé · vérifiez avant de restaurer"))),
          e(Button,{size:"sm",disabled:busy||videoLocked,onClick:()=>trashAction("restore",x.key)},files.length>1?tr("Restore ","Restaurer les ")+files.length+tr(" files"," fichiers"):tr("Restore file", "Restaurer le fichier")))),
        !!bin.items.length && e("div",{className:"pdc-confirm pdc-vhead"},
          e("strong",null,bytes(bin.items.reduce((n,x)=>n+x.size,0))+tr(" · Permanently delete all files listed above?", " · Supprimer définitivement tous les fichiers ci-dessus ?")),
          e(Button,{variant:"danger",disabled:busy||videoLocked||bin.items.some(x=>!x.ready),onClick:()=>trashAction("empty")},tr("Empty trash (", "Vider la corbeille (")+bin.items.length+")"))),
      imageReview && e(ReviewDialog,{title:trash?tr("Move images to trash", "Mettre les images à la corbeille"):tr("Permanent deletion", "Suppression définitive"),close:()=>setImageReview(null)},
        e("p",null,trash?tr("Files can be restored. Stash records and metadata will be removed.", "Les fichiers pourront être restaurés. Les fiches et métadonnées Stash seront supprimées."):tr("These images and files will be permanently deleted.", "Ces images et leurs fichiers seront définitivement supprimés.")),
        imageMany.length>0 && e("p",{className:"text-warning"},imageMany.length+tr(imageMany.length===1?" image has several files. All of them are removed: ":" images have several files. All of them are removed: ",imageMany.length===1?" image a plusieurs fichiers. Ils partent tous : ":" images ont plusieurs fichiers. Ils partent tous : ")+imageFiles+tr(" files in total."," fichiers au total.")),
        imageMany.map(id=>e("div",{key:id,className:"pdc-event"},e("div",{style:{overflowWrap:"anywhere"}},e("strong",null,"#"+id),fileList(imagePaths(id))))),
        e("p",null,imageReview.filter(id=>!imageMany.includes(id)).map(id=>"#"+id).join(", ")),
        e(Button,{variant:"danger",disabled:busy,onClick:confirmImages},(trash?tr("Move to trash (", "Mettre à la corbeille ("):tr("Delete permanently (", "Supprimer définitivement ("))+imageReview.length+")")),
      removal && e(RemovalReview,{trash,rows:removal,quality,client,locked:!canEdit,close:()=>setRemoval(null),submit:deleteSelected}),
      blacklist && e(ReviewDialog,{title:tr("Ignored media (", "Médias ignorés (")+blacklist.length+")",close:()=>setBlacklist(null)},
        e("p",null,tr("Hidden from all matches until restored. Files remain in Stash.", "Masqués dans toutes les correspondances jusqu’à leur réintégration. Les fichiers restent dans Stash.")),
        !blacklist.length && e("p",null,tr("No ignored videos.", "Aucune vidéo ignorée.")),
        blacklist.map(x=>e("div",{className:"pdc-event",key:x.scene_id},
          e("div",{style:{overflowWrap:"anywhere"}},"#"+x.scene_id+" · "+(x.title||x.path||""),e("small",null," ",x.path)),
          e(Button,{size:"sm",disabled:!canEdit,onClick:()=>mediaList("restore",[x.scene_id])},tr("Restore", "Réintégrer"))))),
      history && e(HistoryDialog,{data:history,close:()=>setHistory(null),busy,locked:videoLocked,next:openHistory,restore:(a,b)=>decide("restore",a,b)}),
      merge && e(MergeDialog,{plan:merge,close:()=>setMerge(null),apply:applyMerge,busy,error:mergeError,blocked:sampleMode||running}),
      showPreview && e('p',{role:'status'},'Provisional matches · comparison only. Final groups may change.'),
      showHelp ? e("div", { className: "pdc-help" },
        e("div", { className: "pdc-help-head" }, e("strong", null, tr("Help", "Aide")),
          e(Button, { size: "sm", variant: "outline-secondary", onClick: () => setShowHelp(false) }, tr("Close", "Fermer"))),
        e("p",null,tr("J / K · Navigate groups   ·   C · Compare   ·   1–9 · Keep   ·   ", "J / K · Parcourir les groupes   ·   C · Comparer   ·   1–9 · Conserver   ·   "),e("a",{href:NATIVE_ROUTE},tr("Built-in checker", "Détecteur intégré"))),
        renderHelp()) : null,
      showSettings ? (() => {
        const groups = [];
        CFG_FIELDS().forEach((f) => { if (!groups.includes(f.g)) groups.push(f.g); });
        const fieldVal = (f) => f.k in draft ? draft[f.k] : (cfg && cfg[f.k] != null ? String(cfg[f.k]) : "");
        const setField = (k, v) => { setDraft((d) => Object.assign({}, d, { [k]: v })); setCfgMsg(null); };
        return e("div", { className: "pdc-help pdc-settings" },
          e("div", { className: "pdc-help-head" },
            e("strong", null, tr("Plugin settings", "Réglages du plugin")),
            e("div", { className: "pdc-set-actions" },
              cfgMsg ? e("span", { className: "pdc-set-msg" }, cfgMsg) : null,
              e(Button, { size: "sm", variant: "success", disabled: !Object.keys(draft).length,
                onClick: saveSettings }, tr("Save", "Enregistrer")),
              e(Button, { size: "sm", variant: "outline-warning", onClick: resetSettings }, tr("Reset defaults", "Réinitialiser")),
              e(Button, { size: "sm", variant: "outline-secondary", onClick: () => setShowSettings(false) }, tr("Close", "Fermer")))),
          e("section", { className: "pdc-set-sec" },
            e("h4", null, tr("File removal", "Suppression des fichiers")),
            trashSwitch()),
          e("section", { className: "pdc-set-sec" },
            e("h4", null, tr("Navbar (this browser)", "Barre de navigation (ce navigateur)")),
            e("div", { className: "pdc-set-grid" },
              e("label", { className: "pdc-set-field" },
                e("span", { className: "pdc-set-lbl" }, tr("Show the plugin in the top bar as", "Accès dans la barre supérieure")),
                e(Form.Control, { as: "select", size: "sm", value: isNavPref(navPref) ? navPref : "",
                  onChange: (ev) => { setNavPref(ev.target.value); setNavPrefStored(ev.target.value); } },
                  e("option", { value: "" },
                    tr(`Follow Settings > Plugins${navPrefServer ? ` (currently: ${navPrefServer})` : " (not set = both)"}`, `Suivre Réglages > Plugins (${navPrefServer || "les deux"})`)),
                  NAV_PREFS().map((p) => e("option", { key: p[0], value: p[0] }, p[1]))),
                e("span", { className: "pdc-set-help" },
                  tr("browser override of the server-wide 'Top bar access' setting; applies on the next navigation or reload", "Ce choix remplace celui du serveur dans ce navigateur à la prochaine navigation ou actualisation."))))),
          cfg == null ? e("p", null, tr("Loading config...", "Chargement des réglages…"))
            : groups.map((g) => e("section", { key: g, className: "pdc-set-sec" },
                e("h4", null, g),
                e("div", { className: "pdc-set-grid" },
                  CFG_FIELDS().filter((f) => f.g === g).map((f) =>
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
            tr("Settings apply to the NEXT scan. FFmpeg paths and image/gallery thresholds are on ", "Réglages appliqués à la prochaine analyse. Chemins FFmpeg et seuils des images et galeries dans "),
            e("a", { href: "/settings?tab=plugins" }, tr("Settings > Plugins", "Réglages > Plugins")),
            tr("; gallery dry-run / skip toggles live in the Images toolbar.", ". Les options de création et d’exclusion des galeries se trouvent dans Images.")));
      })() : null,
      scan.omitted>0 && e("p",null,scan.omitted+tr(" pairs skipped after review or library changes.", " paires écartées après le tri ou une modification de la bibliothèque.")),
      scan.external_pause && running && e("p",{className:"pdc-note"},
        tr("This worker was suspended on the host. Its progress is saved. Stash queue controls do not apply.", "Ce traitement a été suspendu sur le serveur. Sa progression est enregistrée. La file Stash ne peut pas le contrôler.")),
      (scan.errors || scan.confirm_failed) ? e("details", { className:"pdc-issues" },
        e("summary", null, [scan.errors && (scan.errors+tr(" skipped scenes", " scènes ignorées")), scan.confirm_failed && (scan.confirm_failed+(scan.confirm_failed===1?tr(" unverified pair"," paire non vérifiée"):tr(" unverified pairs", " paires non vérifiées")))].filter(Boolean).join(" · ")),
        scan.confirm_failed > 0 && e("p",null,tr("Video confirmation failed for these pairs. Earlier matches remain provisional.", "Échec de confirmation pour ces paires. Les correspondances restent provisoires.")),
        scan.retry_error && e("p",{role:"alert"},tr("Retry stopped. Check files and settings. Previous results kept.","Nouvel essai arrêté. Vérifiez les fichiers et les réglages. Résultats précédents conservés.")),
        !running && scan.failed_files?.length>0 && e(Button,{size:"sm",disabled:pending||busy||selected.size>0,
          onClick:()=>control("retry_failed",{started_at:scan.started_at})},tr("Retry all failed files","Réessayer tous les fichiers en échec")),
        ...(scan.failed_files||[]).map(item=>e("div",{key:"failed-"+item.id,className:"pdc-retry-row"},
          e("a",{href:"/scenes/"+item.id,target:"_blank",rel:"noreferrer"}, "#"+item.id+" "+item.name),
          e("span",null,({empty:tr("No frames sampled","Aucune image extraite"),timeout:tr("FFmpeg timeout","Délai FFmpeg dépassé"),
            previous_timeout:tr("Timeout recorded in earlier log","Délai dépassé dans le journal précédent"),
            decoder:tr("Decoder error","Erreur de décodage"),missing:tr("File missing","Fichier introuvable"),
            changed:tr("File changed or excluded","Fichier modifié ou exclu")})[item.reason]||tr("Unknown decode failure","Échec de décodage non précisé"),
            " · "+item.pairs+(item.pairs===1?tr(" pair"," paire"):tr(" pairs"," paires"))),
          e(Button,{size:"sm",variant:"outline-info",disabled:pending||busy||running||selected.size>0,
            onClick:()=>control("retry_failed",{scene_id:item.id,started_at:scan.started_at})},tr("Retry","Réessayer")))),
        ...(scan.failures || []).map(item=>e("div",{key:item.id},
          e("a",{href:"/scenes/"+item.id,target:"_blank",rel:"noreferrer"},tr("Scene ", "Scène ")+item.id)," — ",item.reason)),
        scan.errors > (scan.failures||[]).length && e("small",null,tr("Only the first reported scenes are listed.", "Seules les premières scènes signalées sont affichées."))) : null,
      err ? e("div",{className:"pdc-error",role:"alert"},String(err).replace(/^Error:\s*/i,""),
        e(Button,{size:"sm",variant:"outline-secondary",onClick:()=>setErr(null)},tr("Dismiss", "Fermer"))) : null,
      media === "video"
        ? e(React.Fragment, null,
            e("div",{className:"pdc-results"},
              e("div",{className:"pdc-tabs"},tabBtn("ALL",tr("All (", "Tout (")+source.length+")"),
                tabBtn("DUPLICATE",tr("Duplicate", "Doublon")),tabBtn("PART",tr("Part", "Extrait")),tabBtn("CUT",tr("Cut/Montage", "Coupe/Montage"))),
              e("div",{className:"pdc-options"},
                e(Button,{size:"sm",variant:filterCount?"primary":"outline-secondary","aria-expanded":showFilters,
                  onClick:()=>setShowFilters(x=>!x)}, tr("Filters", "Filtres")+(filterCount?" ("+filterCount+")":"")),
                e("label",null,tr("View", "Affichage"),e("select",{"aria-label":tr("View", "Affichage"),value:layout,onChange:ev=>setLayout(ev.target.value)},
                  ["grid","list","compact"].map(mode=>e("option",{key:mode,value:mode},tr(mode[0].toUpperCase()+mode.slice(1),{grid:"Grille",list:"Liste",compact:"Compact"}[mode]))))))),
            showFilters && e(ReviewFilters,{filters,update:updateFilters,total:source.length,count:clusters.length,manual:keepMode==="MANUAL"}),
            e("div", { className: "pdc-keepbar pdc-review-tools" },
              e("strong",null,clusters.length+(clusters.length===1?tr(" group", " groupe"):tr(" groups", " groupes"))),
              e("label",null,tr("Keep", "Conserver"),e("select",{"aria-label":tr("Keep", "Conserver"),value:keepMode,onChange:ev=>switchKeepMode(ev.target.value)},
                KEEP_MODES().map(m=>e("option",{key:m.key,value:m.key},m.label)))),
              keepMode==="MANUAL" && e("small",{className:"text-warning"},tr("Manual selection · no protected copy", "Sélection manuelle · aucune copie protégée")),
              sampleMode && e("small",null,tr("Select a video to simulate removal. Ignore a match hides only the link.", "Sélectionnez une vidéo pour simuler sa suppression. Ignorer une correspondance masque seulement le lien.")),
              !!hidden.size && e(Button,{size:"sm",onClick:()=>{setHidden(new Set());setSelected(new Set());setVKeepers({});}},tr("Undo simulation (", "Annuler la simulation (")+hidden.size+")"),
              canEdit && keepMode !== "MANUAL" ? (() => {
                const n = clusters.reduce((a, c) => a + dupIdsOf(c).length, 0);
                return n > 0 ? e(Button, { size: "sm", variant: "outline-secondary", className: "pdc-selall",
                  onClick: () => selectAllDups(clusters),
                  title: tr("tick every non-kept file of every group, following the keep mode", "Cocher tous les fichiers non protégés des groupes filtrés") },
                  tr(`Select all duplicates (${n})`, `Sélectionner tous les doublons (${n})`)) : null;
              })() : null))
        : e(React.Fragment, null,
            e("div", { className: "pdc-keepbar" },
              e("span", { className: "pdc-keeplbl" }, tr("Keep:", "Conserver")),
              IKEEP_MODES().map((m) => e(Button, { key: m.key, size: "sm",
                variant: iKeepMode === m.key ? "success" : "outline-secondary",
                className: "pdc-tab", onClick: () => switchIKeepMode(m.key) }, m.label)),
              e("span", { className: "pdc-keeplbl pdc-matchlbl" }, tr("Match:", "Correspondance")),
              IMATCH_MODES().map((m) => e(Button, { key: m.key, size: "sm",
                variant: iMatch === m.key ? "primary" : "outline-secondary",
                className: "pdc-tab", onClick: () => switchIMatch(m.key),
                title: m.key === "exact" ? tr("identical phash only (distance 0)", "Empreinte identique uniquement (distance 0)")
                  : m.key === "strict" ? tr("near-identical (distance <= 2)", "Quasi identique (distance ≤ 2)")
                  : tr("up to the configured duplicate threshold", "Jusqu’au seuil de doublons configuré") }, m.label)),
              e("span", { className: "pdc-keephint" },
                iKeepMode === "MANUAL" ? tr("free selection: tick anything in every group, the largest included", "Sélection libre, y compris la plus grande image du groupe")
                : iKeepMode === "LARGEST" ? tr("keeps the biggest image of each group (resolution, then size)", "Conserve la plus grande image de chaque groupe (résolution puis taille)")
                : tr(`keeps the ${iKeepMode === "NEWEST" ? "most recently" : "earliest"} added image of each group`, `Conserve l’image ajoutée ${iKeepMode==="NEWEST"?"en dernier":"en premier"} dans chaque groupe`)),
              iKeepMode !== "MANUAL" ? (() => {
                const n = iClusters.reduce((a, c) => a + imgDups(c).length, 0);
                return n > 0 ? e(Button, { size: "sm", variant: "outline-danger", className: "pdc-selall",
                  onClick: selectAllImgDups,
                  title: tr("tick every non-kept image of every group, following the keep mode", "Cocher toutes les images non protégées de chaque groupe") },
                  tr(`Select all duplicates (${n})`, `Sélectionner tous les doublons (${n})`)) : null;
              })() : null),
            e("div", { className: "pdc-imgbar" },
              iSummary ? e("span", { className: "pdc-status" },
                tr(`${iSummary.pairs_left ?? 0} pairs left to review - `, `${iSummary.pairs_left ?? 0} paires restant à revoir · `)
                + tr(`last scan: ${iSummary.images || 0} images`, `dernière analyse : ${iSummary.images || 0} images`)
                + (iSummary.library ? tr(` of the ${iSummary.library} in Stash`, ` sur les ${iSummary.library} de Stash`) : "")
                + (iSummary.finished_at ? tr(", ", ", le ") + new Date(iSummary.finished_at * 1000).toLocaleString(lang) : "")
                + tr(` - ${iSummary.similar_clusters || 0} similar clusters - `, ` · ${iSummary.similar_clusters||0} groupes similaires · `)
                + tr(`${iSummary.galleries_created || 0} galleries${(iSummary.planned_galleries || 0) ? ` (${iSummary.planned_galleries} planned)` : ""}`, `${iSummary.galleries_created||0} galeries (${iSummary.planned_galleries||0} prévues)`)) : null,
              e(Form.Check, { type: "switch", id: "pdc-dry", className: "pdc-dry",
                checked: !dryRun, onChange: toggleDryRun,
                label: dryRun
                  ? tr("Group similar images into galleries: OFF (scan only reports)", "Regrouper les images similaires en galeries · désactivé (rapport uniquement)")
                  : tr("Group similar images into galleries: ON (created on next scan)", "Regrouper les images similaires en galeries · activé (création à la prochaine analyse)") }),
              e(Form.Check, { type: "switch", id: "pdc-skipgal", className: "pdc-dry",
                checked: skipGal, onChange: toggleSkipGal,
                label: tr("Ignore images already in a gallery", "Ignorer les images déjà dans une galerie") }),
              e(Form.Control, { type: "text", size: "sm", className: "pdc-exclude",
                placeholder: tr("Skip gallery IDs (e.g. 3,17)", "Exclure les galeries (ex. 3,17)"), value: excludeIds,
                onChange: (ev) => setExcludeIds(ev.target.value), onBlur: applyExclude }),
              iKeepMode !== "MANUAL" ? (() => { const n = iClusters.reduce((a, c) => a + imgDups(c).length, 0);
                return n > 0 ? e(Button, { variant: "danger", size: "sm", disabled: busy, onClick: deleteAllImgDups },
                  tr(`Delete all duplicates (${n})`, `Supprimer tous les doublons (${n})`)) : null; })() : null)),
      media==="video" && !sampleMode ? (picked.length>0 && !showPreview && e("div",{className:"pdc-delbar pdc-floating"},
        e("strong",null,picked.length+tr(" selected · ", " dans la sélection · ")+estimate(pickedIds,quality)),
        e(Button,{size:"sm",variant:"outline-light",onClick:()=>setSelected(new Set())},tr("Clear", "Vider la sélection")),
        e(Button,{size:"sm",variant:"outline-warning",disabled:!canEdit,onClick:()=>mediaList("block",pickedIds)},tr("Ignore selected", "Ignorer la sélection")),
        removeButton())) :
      !showPreview && selected.size > 0
        ? e("div", { className: "pdc-delbar" },
            e("span", null, tr(`${selected.size} selected`, `${selected.size} dans la sélection`), media==='video'?' · '+estimate([...selected].filter(id=>!vClusters.some(c=>keeperOf(c)===id)),quality):null),
            sampleMode ? e(Button,{variant:"warning",size:"sm",disabled:videoLocked||busy||pending,onClick:()=>{
              const protectedIds=new Set(clusters.map(keeperOf));
              const ids=clusters.flatMap(membersOf).map(m=>m.scene_id).filter(id=>selected.has(id)&&!protectedIds.has(id));
              if(ids.length)setSimulate(ids);
            }},tr("Preview removal", "Aperçu de la suppression")) :
            e(Button, { variant: "danger", size: "sm", disabled: sampleMode || busy || pending || (videoLocked && media==='video'), onClick: deleteSelected },
              busy ? tr("Deleting...", "Suppression…") : tr(`Delete ${selected.size} ${media === "image" ? "image" : "file"}(s) `, `Supprimer ${selected.size} ${media==="image"?"image(s)":"fichier(s)"}`)),
            e(Button, { variant: "outline-secondary", size: "sm", disabled: busy, onClick: () => setSelected(new Set()) }, tr("Clear", "Vider la sélection")))
        : null,
      clusters.length === 0
        ? e("div", { className: "pdc-empty" }, media==="video" && source.length ? tr("No groups match these filters.", "Aucun groupe ne correspond aux filtres.") : running ? tr("Scanning...", "Analyse en cours…")
            : media === "image" && !iLoaded ? (err ? null : tr("Loading...", "Chargement…"))
            : media === "image" && iSummary?.images ? tr("No image duplicates left at this match level. Run a scan to compare the images added since.", "Aucun doublon d’image restant à ce niveau de correspondance. Lancez une analyse pour comparer les images ajoutées depuis.")
            : tr(`No ${media} duplicates yet. Run a scan.`, `Aucun doublon ${media==="image"?"d’image":"vidéo"}. Lancez une analyse.`))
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
                    tr(`Showing ${visibleClusters.length} of ${clusters.length} group(s)`, `${visibleClusters.length} groupes affichés sur ${clusters.length}`)),
                  e(Button, { variant: "outline-secondary", size: "sm",
                    onClick: () => setVisibleCount((n) => n + CLUSTERS_PAGE_SIZE) },
                    tr(`Load ${Math.min(CLUSTERS_PAGE_SIZE, clusters.length - visibleCount)} more`, `Afficher ${Math.min(CLUSTERS_PAGE_SIZE,clusters.length-visibleCount)} de plus`)),
                  e(Button, { variant: "outline-secondary", size: "sm",
                    onClick: () => setVisibleCount(clusters.length) }, tr("Show all", "Tout afficher")))
              : null));
  };

  // ---- nav entries ------------------------------------------------------- //
  // Use Stash's grid and link markup so Ember can style the same entry.
  function NavEntry({utility}) {
    const [pref, setPref] = React.useState(getNavPref);
    React.useEffect(() => {
      const update = () => setPref(getNavPref());
      navListeners.add(update);
      update();
      return () => navListeners.delete(update);
    }, []);
    if (utility) return pref === "menu" ? null : e(NavButton);
    if (pref === "icon") return null;
    return e(api.libraries.Bootstrap.Nav.Link, {
      as: "div", eventKey: ROUTE, className: "col-4 col-sm-3 col-md-2 col-lg-auto"
    }, e(api.libraries.ReactRouterDOM.NavLink, {
      to: ROUTE, activeClassName: "active",
      className: "pdc-menu-link btn minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center",
      title: tr("Partial Duplicate Checker", "Détecteur de doublons partiels")
    }, e(Icon, { icon: FA.faClone, className: "nav-menu-icon d-block d-xl-inline mb-2 mb-xl-0" }),
    e("span", {className: "pdc-menu-label"}, tr("Partial Dup", "Doublons"))));
  }
  const NavButton = () =>
    e(Button, { className: "nav-utility minimal", title: tr("Partial Duplicate Checker", "Détecteur de doublons partiels"),
      variant: "secondary", onClick: () => navigateTo(ROUTE) }, e(Icon, { icon: FA.faClone }));

  try { api.register.route(ROUTE, PartialDupPage); }
  catch (ex) { console.error(`${LOG} register.route failed`, ex); }
  try {
    if (!sampleMode) api.patch.before("MainNavBar.UtilityItems", function (props) {
      return [{ ...props, children: e(React.Fragment, null, props.children, e(NavEntry, {utility:true})) }];
    });
  } catch (ex) { console.error(`${LOG} navbar patch failed`, ex); }
  try {
    api.patch.before("MainNavBar.MenuItems", function (props) {
      if (sampleMode) return [{children:e(React.Fragment,null,props.children,
        e("a",{href:ROUTE,className:"nav-link pdc-test-link",title:"Isolated review sample"},"DupChecker Test"))}];
      return [{ ...props, children: e(React.Fragment, null, props.children, e(NavEntry)) }];
    });
  } catch (ex) { console.error(`${LOG} menu patch failed`, ex); }

  console.log(`${LOG} plugin loaded (v0.21.5)`);
})();
