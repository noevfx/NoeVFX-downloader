/* ============================================================================
   Noe VFX Downloader — Service Worker v3.2.11  (noevfx.com)
   - Detecção persistente (sobrevive à suspensão do service worker)
   - Detecta por extensão de arquivo E pelo tipo do conteúdo (Content-Type)
   - Badge vermelho com número branco = vídeos encontrados na aba
   - Fila de downloads individuais, "baixar todos" e cancelar
   - Só aceita pedidos sensíveis (config, pasta) vindos das páginas da extensão
   ========================================================================== */
"use strict";

// i18n dos menus de contexto
try { importScripts("i18n.js"); } catch (_) {}
const t = (k, ...s) => (globalThis.__nvfT ? globalThis.__nvfT(k, ...s) : k);

const SERVER = "http://127.0.0.1:8765";
const HDRS = { "Content-Type": "application/json", "X-NoeVFX-Client": "1" };
const REQUIRED_API = 2;               // versão mínima do protocolo do servidor local
const MAX_STREAMS = 10;               // histórico rotativo por aba: no máximo 10 vídeos mais recentes
const MAX_CT_STREAMS = 6;             // itens achados só pelo Content-Type (evita encher com segmentos)
const SESSION = chrome.storage && chrome.storage.session;
const EXT_URL = chrome.runtime.getURL("");
const QUALITIES = ["best", "1080", "720", "audio"];

const DEFAULT_CONFIG = {
  output_dir: "",
  hover_action: "menu",        // "menu" = confirmar pasta | "direct" = salvar direto
  default_quality: "best",
  use_cookies: true,
  organize_by_site: false,
  fab_enabled: true,           // ícone flutuante sobre os vídeos
  browser_history: true,       // registra na bandeja de downloads do navegador
  onboarded: false
};

const IGNORE_RE = /\/range\/prot\/|[?&](bytestart|byteend)=|\/drm\/(cenc|widevine|playready|fairplay)|(\/|[-_.])(segment|seg|frag|fragment|chunk|init)[-_\d]*\.(mp4|m4v|m4a|webm)(\?|#|$)|\.(ts|m4s|m4f|cmfv|cmfa|cmft|aac|vtt|srt|jpg|jpeg|png|gif|webp|avif|svg|css|js|json|woff2?|ico|txt|xml|webmanifest)(\?|#|$)|doubleclick|googlesyndication|adsystem|scorecardresearch|googletagmanager|google-analytics|adservice|pubmatic|rubiconproject/i;

const MEDIA_EXT_RE = /\.(m3u8|mpd|mp4|webm|m4v|mov|m4a|mkv|flv|ogv)(\?|#|$)/i;

// vídeo/áudio/manifesto reconhecido pelo cabeçalho Content-Type (URLs sem extensão, inclusive via fetch/XHR/Worker)
// Ignora video/mp2t isolado para não listar centenas de pedaços .ts de HLS.
const CT_RE = /^(video\/(?!mp2t\b)|audio\/(mp4|mpeg|aac|ogg|webm|wav|x-wav|flac|x-m4a|mpegurl|x-mpegurl)|application\/(vnd\.apple\.mpegurl|x-mpegurl|dash\+xml))/i;
// o YouTube é baixado pela URL da página (yt-dlp); pedaços de "videoplayback" não servem
const SKIP_CT_HOST_RE = /(^|\.)(googlevideo\.com|youtube\.com|ytimg\.com|cdninstagram\.com|fbcdn\.net|tiktokcdn(-us|-eu)?\.com|tiktokv\.com|tiktok\.com|byteoversea\.com|ibytedtos\.com|ttwstatic\.com|tiktokw\.us|ibyteimg\.com|twimg\.com|pinimg\.com)$/i;
// Instagram/Facebook: o vídeo vem em pedaços (video-only/audio-only, bytestart/byteend) que não tocam sozinhos.
// O download certo é pela URL do post/página (yt-dlp), que o content script informa.
const FRAG_HOST_RE = /(^|\.)(cdninstagram\.com|fbcdn\.net|tiktokcdn(-us|-eu)?\.com|tiktokv\.com|tiktok\.com|byteoversea\.com|ibytedtos\.com|ttwstatic\.com|tiktokw\.us|ibyteimg\.com|twimg\.com|pinimg\.com)$/i;

/* ---------------------------------------------------------------- util ---- */
const now = () => Date.now();
const isHttp = (u) => typeof u === "string" && u.length < 4096 && /^https?:\/\//i.test(u);

async function fetchJson(url, opts = {}, timeout = 9000) {
  const ctl = new AbortController();
  const tm = setTimeout(() => ctl.abort(), timeout);
  try {
    const r = await fetch(url, { ...opts, signal: ctl.signal, cache: "no-store" });
    const data = await r.json().catch(() => ({}));
    return { ok: r.ok, status: r.status, data };
  } catch (e) {
    // socket recusado ou abortado: o app local está fora do ar (ou travou) —
    // nunca vazar o texto do Chrome ("Failed to fetch") para a interface
    return { ok: false, offline: true, error: "Servidor local offline", data: {} };
  } finally {
    clearTimeout(tm);
  }
}

function classify(url) {
  if (/\.m3u8/i.test(url)) return "HLS";
  if (/\.mpd/i.test(url)) return "DASH";
  if (/\.mp4/i.test(url)) return "MP4";
  if (/\.webm/i.test(url)) return "WebM";
  if (/\.(m4a|mp3)/i.test(url)) return "Áudio";
  if (/youtube\.com\/watch/i.test(url)) return "YouTube";
  if (/vimeo\.com/i.test(url)) return "Vimeo";
  return "Player";
}

function kindFromContentType(ct) {
  if (/mpegurl/i.test(ct)) return "HLS";
  if (/dash\+xml/i.test(ct)) return "DASH";
  if (/^audio\//i.test(ct)) return "Áudio";
  if (/webm/i.test(ct)) return "WebM";
  return "MP4";
}

/* Agrupa variantes de qualidade do MESMO vídeo (uma pasta = um vídeo). */
function groupKey(url, collapseDigits) {
  try {
    const u = new URL(url);
    let p = u.pathname;
    if (/\.(m3u8|mpd)$/i.test(p)) p = p.replace(/\/[^/]*$/, "");
    if (collapseDigits) p = p.replace(/\d+/g, "#");
    // Vídeos identificados por query param (ex.: youtube.com/watch?v=ID, facebook.com/watch/?v=ID)
    // nunca podem cair no mesmo grupo só porque compartilham /watch
    const vid = u.searchParams.get("v") || u.searchParams.get("video_id");
    if (vid) return u.hostname + p + "?v=" + vid;
    return u.hostname + p;
  } catch (_) {
    return url;
  }
}

/* Quem pediu o arquivo (a página/iframe do player). Muitos players (Hotmart, Vimeo privado...) só liberam o
   vídeo com o Referer do iframe do player, não o da página de fora. */
function refFrom(d) {
  try {
    if (d && isHttp(d.documentUrl)) return d.documentUrl.slice(0, 2000);
    const o = (d && d.initiator) || "";
    return /^https?:/i.test(o) ? new URL(o).origin + "/" : "";
  } catch (_) {
    return "";
  }
}

function findItem(url) {
  for (const list of MEM.values()) {
    const hit = list.find((x) => x.url === url);
    if (hit) return hit;
  }
  return null;
}

/* Quem mandou a mensagem: página da própria extensão (popup/opções) ou content script? */
const isExtPage = (s) => !!(s && s.id === chrome.runtime.id && typeof s.url === "string" && s.url.startsWith(EXT_URL));

/* ------------------------------------------------------- store por aba ---- */
const MEM = new Map();          // tabId -> [streams]
const THUMB = new Map();        // tabId -> thumb da página
const PAGE_TITLE = new Map();   // tabId -> título
const dirty = new Set();
const dirtyBadge = new Set();
let flushTimer = null;
let badgeTimer = null;

function sessionGet(keys) {
  return new Promise((res) => {
    if (!SESSION) return res({});
    try {
      SESSION.get(keys).then((r) => res(r || {})).catch(() => res({}));
    } catch (_) {
      res({});
    }
  });
}

function scheduleFlush(tabId) {
  dirty.add(tabId);
  if (flushTimer) return;
  flushTimer = setTimeout(async () => {
    flushTimer = null;
    const ids = [...dirty];
    dirty.clear();
    if (!SESSION) return;
    const patch = {};
    ids.forEach((id) => {
      patch["t" + id] = MEM.get(id) || [];
      patch["m" + id] = { thumb: THUMB.get(id) || "", title: PAGE_TITLE.get(id) || "" };
    });
    try { await SESSION.set(patch); } catch (_) {}
  }, 250);
}

async function hydrate(tabId) {
  const r = await sessionGet(["t" + tabId, "m" + tabId]);
  const meta = r["m" + tabId];
  if (meta && typeof meta === "object") {
    if (meta.thumb && !THUMB.has(tabId)) THUMB.set(tabId, meta.thumb);
    if (meta.title && !PAGE_TITLE.has(tabId)) PAGE_TITLE.set(tabId, meta.title);
  }
  const seed = r["t" + tabId];
  if (!Array.isArray(seed) || !seed.length) return;
  const cur = MEM.get(tabId);
  if (!cur || !cur.length) {
    const copy = seed.slice();
    trimStreams(copy);
    MEM.set(tabId, copy);
    return;
  }
  const seen = new Set(cur.map((x) => x.url));
  const extra = seed.filter((x) => !seen.has(x.url));
  if (extra.length) {
    cur.push(...extra);
    trimStreams(cur);
    scheduleFlush(tabId);
    scheduleBadge(tabId);
  }
}

function listOf(tabId) {
  let l = MEM.get(tabId);
  if (!l) {
    l = [];
    MEM.set(tabId, l);
    hydrate(tabId);
  }
  return l;
}

// cores uma vez só (valem para todas as abas); por aba só o número
try {
  chrome.action.setBadgeBackgroundColor({ color: "#E01B24" });
  if (chrome.action.setBadgeTextColor) chrome.action.setBadgeTextColor({ color: "#FFFFFF" });
} catch (_) {}


/* A miniatura da página (og:image) só serve quando há UM vídeo na aba. Com vários, repeti-la em todos os itens
   faz parecer que são o mesmo vídeo (e o usuário baixa o errado). */
function withThumbs(tabId) {
  const list = listOf(tabId);
  const single = new Set(list.map((x) => x.group || groupKey(x.url))).size <= 1;
  const pageThumb = single ? THUMB.get(tabId) || "" : "";
  return list.map((x) => (x.thumb ? x : pageThumb ? { ...x, thumb: pageThumb } : x));
}

function scheduleBadge(tabId) {
  dirtyBadge.add(tabId);
  if (badgeTimer) return;
  badgeTimer = setTimeout(() => {
    badgeTimer = null;
    const ids = [...dirtyBadge];
    dirtyBadge.clear();
    ids.forEach(paintBadge);
  }, 120);
}

function buildGroupKeyFn(list) {
  // o mesmo vídeo do G1 chega pelo player (/v/ID/) e pelo HLS de rede (…/ID.m3u8): conta uma vez só (igual ao popup)
  const gids = list.map((x) => (x.kind === "Globo/G1" && (String(x.url).match(/\/v\/(\d{7,})/) || [])[1]) || "").filter(Boolean);
  return (x) => {
    const own = x.kind === "Globo/G1" && (String(x.url).match(/\/v\/(\d{7,})/) || [])[1];
    if (own) return "globo:" + own;
    for (const id of gids) if (new RegExp("(^|[^\\d])" + id + "([^\\d]|$)").test(String(x.url).split("?")[0])) return "globo:" + id;
    return x.group || groupKey(x.url);
  };
}

/* Mantém um histórico rolante de no máximo MAX_STREAMS (10) vídeos distintos mais recentes na aba.
   Em feeds infinitos (TikTok, Reels, X, LinkedIn, YouTube Home), vídeos antigos vão saindo conforme o usuário rola. */
function trimStreams(list) {
  if (!Array.isArray(list) || !list.length) return;
  const keyOf = buildGroupKeyFn(list);
  const keptGroups = new Set();
  const kept = [];
  for (const x of list) {
    const k = keyOf(x);
    if (!keptGroups.has(k)) {
      if (keptGroups.size >= MAX_STREAMS) continue;
      keptGroups.add(k);
    }
    kept.push(x);
    if (kept.length >= MAX_STREAMS * 2) break;
  }
  if (kept.length !== list.length) {
    list.length = 0;
    kept.forEach((x) => list.push(x));
  }
}

function paintBadge(tabId) {
  const list = MEM.get(tabId) || [];
  const keyOf = buildGroupKeyFn(list);
  const n = new Set(list.map(keyOf)).size;
  try { chrome.action.setBadgeText({ tabId, text: n ? String(n) : "" }).catch(() => {}); } catch (_) {}
}

/* Pinterest: os vídeos do feed chegam por HLS/MP4 de pinimg.com (não vão para a lista: a lista mostra o PIN). Guarda só o endereço
   por "hash" do vídeo (32 hex, o mesmo do pôster do <video>) para o ícone baixar o vídeo certo quando o cartão não tem link de pin. */
const PIN_MEDIA_RE = /^https:\/\/[\w.-]*pinimg\.com(?::\d+)?\/videos\/.*?([0-9a-f]{32})[^/?#]*\.(m3u8|mp4)(\?|#|$)/i;
const PIN_MEDIA = new Map();            // tabId -> Map(hash -> { mp4, hls })
function notePinMedia(tabId, url) {
  const m = PIN_MEDIA_RE.exec(url);
  if (!m) return;
  let tm = PIN_MEDIA.get(tabId);
  if (!tm) PIN_MEDIA.set(tabId, (tm = new Map()));
  const h = m[1].toLowerCase();
  const e = tm.get(h) || {};
  if (m[2].toLowerCase() === "mp4") { if (!e.mp4 || /_720w\./i.test(url)) e.mp4 = url; }
  else if (!e.hls) e.hls = url;
  tm.set(h, e);
  if (tm.size > 400) tm.delete(tm.keys().next().value);
}
function pinStreamUrl(tabId, hash) {
  const h = String(hash || "").toLowerCase();
  let e = PIN_MEDIA.get(tabId) && PIN_MEDIA.get(tabId).get(h);
  if (!e) for (const tm of PIN_MEDIA.values()) { if (tm.has(h)) { e = tm.get(h); break; } }
  if (!e) return "";
  // várias qualidades do HLS ficam lado a lado (<hash>_360w.m3u8, <hash>_audio.m3u8): a principal é <hash>.m3u8
  return e.mp4 || (e.hls ? e.hls.replace(/_(\d+w|audio)(\.m3u8)/i, "$2") : "");
}

/* HLS: a lista PRINCIPAL (master) declara as faixas (#EXT-X-STREAM-INF / #EXT-X-MEDIA). Muitos players separam a faixa só de
   áudio e a só de imagem (ex.: Squarespace: mpegts-aac-...m3u8 e mpegts-h264-1920:1080.m3u8). Baixar uma delas dá arquivo só com
   áudio ou só com imagem. Regra geral, sem código por site: a extensão lê a lista; se for principal, as faixas dela saem da lista. */
const HLS_KIDS = new Map();             // tabId -> Set("origem+caminho" das faixas declaradas por uma principal)
const HLS_SEEN = new Set();             // listas já lidas (tabId|url)
const hlsKey = (u) => { try { const x = new URL(u); return x.origin + x.pathname; } catch (_) { return u; } };
function isHlsKid(tabId, url) { const k = HLS_KIDS.get(tabId); return !!(k && k.has(hlsKey(url))); }
async function inspectHls(tabId, url) {
  const key = tabId + "|" + url;
  if (HLS_SEEN.has(key) || HLS_SEEN.size > 2000) return;
  HLS_SEEN.add(key);
  let txt = "";
  try {
    const ctl = new AbortController();
    const tm = setTimeout(() => ctl.abort(), 8000);
    const r = await fetch(url, { credentials: "include", cache: "force-cache", signal: ctl.signal });
    clearTimeout(tm);
    if (!r.ok) return;
    txt = (await r.text()).slice(0, 400000);
  } catch (_) { return; }
  if (!/^#EXTM3U/.test(txt.trim()) || !/#EXT-X-STREAM-INF/i.test(txt)) return;   // não é principal
  const kids = HLS_KIDS.get(tabId) || new Set();
  const lines = txt.split(/\r?\n/);
  lines.forEach((l, i) => {
    let u = "";
    const m = l.match(/URI="([^"]+)"/i);
    if (m) u = m[1];
    else if (/^#EXT-X-STREAM-INF/i.test(l)) u = (lines.slice(i + 1).find((x) => x.trim() && !x.startsWith("#")) || "").trim();
    if (!u) return;
    try { kids.add(hlsKey(new URL(u, url).href)); } catch (_) {}
  });
  kids.delete(hlsKey(url));
  HLS_KIDS.set(tabId, kids);
  const list = listOf(tabId);
  const before = list.length;
  const keep = list.filter((x) => !kids.has(hlsKey(x.url)));
  const master = keep.find((x) => x.url === url);
  if (master) master.hlsMaster = 1;
  if (keep.length !== before || master) {
    list.length = 0;
    keep.forEach((x) => list.push(x));
    scheduleFlush(tabId);
    scheduleBadge(tabId);
  }
}

function addStream(tabId, url, kind, extra) {
  if (tabId == null || tabId < 0 || !url) return;
  notePinMedia(tabId, url);
  if (!/^https?:/i.test(url)) return;
  if (IGNORE_RE.test(url)) return;
  if (!(extra && extra.pg)) { try { if (FRAG_HOST_RE.test(new URL(url).hostname)) return; } catch (_) { return; } }
  // veio do padrão de URL: exige extensão de mídia de verdade (evita site.webmanifest etc.)
  if (!kind && !MEDIA_EXT_RE.test(url)) return;
  if (isHlsKid(tabId, url)) return;                    // faixa (só áudio / só imagem) de uma principal já vista

  const list = listOf(tabId);
  const hitIdx = list.findIndex((x) => x.url === url);
  if (hitIdx >= 0) {
    const hit = list[hitIdx];
    let changed = false;
    if (extra && isHttp(extra.ref) && !hit.ref) { hit.ref = extra.ref; changed = true; }
    if (extra && extra.thumb && !hit.thumb && extra.thumb !== THUMB.get(tabId)) { hit.thumb = extra.thumb; changed = true; }
    if (extra && extra.title && !hit.title) { hit.title = extra.title; changed = true; }
    if (extra && extra.pri != null && (hit.pri || 0) !== extra.pri) { hit.pri = extra.pri; changed = true; }
    if (extra && isHttp(extra.fallbackStream) && hit.fallbackStream !== extra.fallbackStream) { hit.fallbackStream = extra.fallbackStream; changed = true; }
    if (extra && extra.linkedinManifest) { hit.linkedinManifest = extra.linkedinManifest; changed = true; }
    // Vídeo revisto/tocando novamente sobe para o topo do histórico rotativo de 10
    if (hitIdx > 0 && extra && (extra.pri || 0) >= 2) {
      list.splice(hitIdx, 1);
      list.unshift(hit);
      hit.ts = ++STREAM_SEQ;
      changed = true;
    }
    if (changed) scheduleFlush(tabId);
    return;
  }

  const byType = !!(extra && extra.ct);
  const group = groupKey(url, byType);
  if (byType) {
    // segmentos numerados (seg_1, seg_2...) viram um só item
    if (list.some((x) => x.group === group)) return;
    if (list.filter((x) => x.ct).length >= MAX_CT_STREAMS) return;
  }

  const item = {
    url,
    kind: kind || classify(url),
    group,
    ts: ++STREAM_SEQ,
    title: (extra && extra.title) || PAGE_TITLE.get(tabId) || ""
  };
  if (byType) item.ct = 1;
  if (extra && isHttp(extra.ref)) item.ref = extra.ref;
  if (extra && extra.pri) item.pri = extra.pri;
  if (extra && extra.pg) item.pg = 1;
  if (extra && isHttp(extra.fallbackStream)) item.fallbackStream = extra.fallbackStream;
  if (extra && extra.linkedinManifest) item.linkedinManifest = extra.linkedinManifest;
  // miniatura da página fica UMA vez por aba (THUMB); o item só guarda a sua se for diferente
  if (extra && extra.thumb && extra.thumb !== THUMB.get(tabId)) item.thumb = extra.thumb;
  list.unshift(item);
  if (/\.m3u8(\?|#|$)/i.test(url) || item.kind === "HLS") inspectHls(tabId, url);
  trimStreams(list);
  scheduleFlush(tabId);
  scheduleBadge(tabId);
}

function setThumb(tabId, thumb, title) {
  if (tabId == null || tabId < 0) return;
  let changed = false;
  if (thumb && typeof thumb === "string" && thumb.length < 200000 && THUMB.get(tabId) !== thumb) {
    THUMB.set(tabId, thumb);
    changed = true;
  }
  if (title && typeof title === "string") {
    const ti = title.slice(0, 300);
    if (PAGE_TITLE.get(tabId) !== ti) PAGE_TITLE.set(tabId, ti);
    const list = listOf(tabId);
    list.forEach((x) => { if (!x.title) { x.title = ti; changed = true; } });
  }
  if (changed) scheduleFlush(tabId);
}

let STREAM_SEQ = 0;
function ingestBatch(tabId, items, frameRef, parentRef) {
  if (tabId == null || !Array.isArray(items) || !items.length) return;
  const batch = items.slice(0, 120);
  const activeUrls = new Set(batch.filter((it) => it && (it.pri || 0) >= 2).map((it) => it.url));
  if (activeUrls.size) {
    listOf(tabId).forEach((x) => { if (!activeUrls.has(x.url) && (x.pri || 0) > 1) x.pri = 1; });
  }
  // Insere de trás para frente: o item #0 (mais ativo/central) fica no índice 0 (topo da pilha)
  for (let i = batch.length - 1; i >= 0; i--) {
    const it = batch[i];
    if (!it) continue;
    // Se o iframe publicou a PRÓPRIA URL (ex.: player.vimeo.com/video/ID), o Referer real é o da página pai, não auto-referer
    const ref = frameRef ? (it.url === frameRef ? (parentRef || "") : frameRef) : (it.ref || "");
    addStream(tabId, it.url, it.kind, ref ? { ...it, ref } : it);
  }
}

function clearTab(tabId) {
  HLS_KIDS.delete(tabId);
  PIN_MEDIA.delete(tabId);
  MEM.delete(tabId);
  THUMB.delete(tabId);
  PAGE_TITLE.delete(tabId);
  dirty.delete(tabId);
  try { SESSION.remove(["t" + tabId, "m" + tabId]).catch(() => {}); } catch (_) {}
  paintBadge(tabId);
}

/* ------------------------------------------------------- sniffer de rede -- */
// 1) URLs com extensão de mídia conhecida
chrome.webRequest.onBeforeRequest.addListener(
  (d) => {
    if (d.tabId < 0) return;
    addStream(d.tabId, d.url, null, { ref: refFrom(d) });
  },
  { urls: ["*://*/*.m3u8*", "*://*/*.mpd*", "*://*/*.mp4*", "*://*/*.webm*", "*://*/*.m4v*", "*://*/*.mov*", "*://*/*.m4a*", "*://*/*.mkv*", "*://*/*.flv*"] }
);

// 2) <video src>, fetch/XHR/Worker ou manifesto SEM extensão na URL: reconhece pelo Content-Type ou Content-Disposition
chrome.webRequest.onHeadersReceived.addListener(
  (d) => {
    if (d.tabId < 0 || (d.statusCode !== 200 && d.statusCode !== 206)) return;
    let ct = "";
    let cd = "";
    for (const h of d.responseHeaders || []) {
      const n = h.name && h.name.toLowerCase();
      if (n === "content-type") ct = h.value || "";
      else if (n === "content-disposition") cd = h.value || "";
    }
    let kind = CT_RE.test(ct) ? kindFromContentType(ct) : "";
    if (!kind && /^application\/(octet-stream|force-download)/i.test(ct) && MEDIA_EXT_RE.test(cd)) {
      kind = classify(cd);
    }
    if (!kind) return;
    try { if (SKIP_CT_HOST_RE.test(new URL(d.url).hostname)) return; } catch (_) { return; }
    addStream(d.tabId, d.url, kind, { ct: 1, ref: refFrom(d) });
  },
  { urls: ["<all_urls>"], types: ["media", "xmlhttprequest", "other"] },
  ["responseHeaders"]
);

chrome.tabs.onRemoved.addListener((tabId) => clearTab(tabId));
chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.status === "loading") clearTab(tabId);
  if (info.title && tab && tab.title) {
    PAGE_TITLE.set(tabId, tab.title);
    const list = MEM.get(tabId) || [];
    let ch = false;
    list.forEach((x) => { if (!x.title) { x.title = tab.title; ch = true; } });
    if (ch) scheduleFlush(tabId);
  }
});

/* ----------------------------------------------------------- configuração */
let CFG = null;
let CFG_AT = 0;
let CFG_ERR = null;

async function getConfig(force) {
  if (!force && CFG && now() - CFG_AT < 20000) return CFG;
  try {
    const r = await fetchJson(SERVER + "/config", { headers: HDRS }, 4000);
    if (r.ok && r.data && typeof r.data === "object") {
      CFG = { ...DEFAULT_CONFIG, ...r.data };
      CFG_AT = now();
      CFG_ERR = null;
      return CFG;
    }
    throw new Error(r.status === 403 ? "forbidden" : "bad");
  } catch (e) {
    CFG_ERR = String(e);
    if (!CFG) {
      try {
        const st = await chrome.storage.local.get("cfg");
        CFG = { ...DEFAULT_CONFIG, ...(st.cfg || {}) };
      } catch (_) {
        CFG = { ...DEFAULT_CONFIG };
      }
    }
    return CFG;
  }
}

async function saveConfig(patch) {
  const r = await fetchJson(SERVER + "/config", {
    method: "POST",
    headers: HDRS,
    body: JSON.stringify(patch)
  }, 8000);
  if (!r.ok) throw new Error((r.data && r.data.error) || "Falha ao salvar");
  CFG = { ...DEFAULT_CONFIG, ...r.data };
  CFG_AT = now();
  try { await chrome.storage.local.set({ cfg: CFG }); } catch (_) {}
  broadcastConfig();
  try { buildMenus(CFG.fab_enabled !== false); } catch (_) {}
  return CFG;
}

/* Quem não é página da extensão só pode ligar/desligar o ícone. */
function sanitizePatch(patch, fromExtPage) {
  if (!patch || typeof patch !== "object") return {};
  if (fromExtPage) return patch;                    // o servidor valida o resto
  const out = {};
  if (typeof patch.fab_enabled === "boolean") out.fab_enabled = patch.fab_enabled;
  if (typeof patch.compat_h264 === "boolean") out.compat_h264 = patch.compat_h264;      // checkbox "H.264 (Premiere)" do painel do vídeo
  if (typeof patch.browser_history === "boolean") out.browser_history = patch.browser_history;
  return out;
}

function broadcastConfig() {
  try {
    chrome.tabs.query({}).then((tabs) => {
      tabs.forEach((tb) => {
        if (tb.id == null) return;
        try {
          chrome.tabs.sendMessage(tb.id, { type: "CONFIG_CHANGED" }, () => {
            if (chrome.runtime.lastError) { /* aba sem content script */ }
          });
        } catch (_) {}
      });
    }).catch(() => {});
  } catch (_) {}
}

/* --------------------------------------------------------------- servidor -- */
let API = { checked: 0, outdated: false };

async function health() {
  const r = await fetchJson(SERVER + "/health", { headers: HDRS }, 4000);
  if (r.status === 403) return { ok: false, forbidden: true };
  const d = r.data || {};
  const outdated = !(Number(d.api_version) >= REQUIRED_API);
  API = { checked: now(), outdated };
  return { ok: r.ok, data: d, outdated };
}

/* --------------------------------------------------------------- cookies - */
async function cookieTxt(urls) {
  const seen = new Set();
  const lines = ["# Netscape HTTP Cookie File"];
  for (const u of urls) {
    if (!u || !/^https?:/i.test(u)) continue;
    let list = [];
    try { list = await chrome.cookies.getAll({ url: u }); } catch (_) { continue; }
    for (const c of list) {
      const id = c.domain + "|" + c.path + "|" + c.name;
      if (seen.has(id)) continue;
      seen.add(id);
      const val = String(c.value).replace(/[\t\r\n]/g, "");   // um TAB/quebra no valor desalinharia as colunas
      const pref = c.httpOnly ? "#HttpOnly_" : "";
      const sub = c.hostOnly ? "FALSE" : "TRUE";
      const exp = c.expirationDate ? Math.floor(c.expirationDate) : Math.floor(now() / 1000) + 86400 * 30;
      lines.push(`${pref}${c.domain}\t${sub}\t${c.path}\t${c.secure ? "TRUE" : "FALSE"}\t${exp}\t${c.name}\t${val}`);
    }
  }
  return lines.length > 1 ? lines.join("\n") + "\n" : "";
}

/* --------------------------------------------- bandeja do navegador ------ */
const HANDED_OFF = new Set();
const WATCHED_JOBS = new Set();
const WATCHED_BATCHES = new Set();
let trayTimer = null;

function pickBestMediaStream(list, pageUrl) {
  if (!Array.isArray(list) || !list.length) return "";
  const rank = (x) => (x.hlsMaster ? 7 : x.kind === "HLS" ? 6 : x.kind === "DASH" ? 5 : x.kind === "MP4" ? 4 : x.kind === "WebM" || x.kind === "HTML5" || x.kind === "Rede" ? 3 : x.kind === "Embed" ? 2 : 1);
  const cands = list.filter((x) => x && isHttp(x.url) && x.url !== pageUrl && !x.pg);
  if (!cands.length) return "";
  cands.sort((a, b) => ((b.pri || 0) - (a.pri || 0)) || (rank(b) - rank(a)));
  return cands[0].url;
}

function persistTrayState() {
  if (!SESSION) return;
  try {
    SESSION.set({
      nvf_tray_jobs: [...WATCHED_JOBS].slice(-100),
      nvf_tray_batches: [...WATCHED_BATCHES].slice(-30),
      nvf_tray_done: [...HANDED_OFF].slice(-200)
    }).catch(() => {});
  } catch (_) {}
}

let trayHydrated = false;
async function hydrateTrayState() {
  if (trayHydrated || !SESSION) return;
  trayHydrated = true;
  try {
    const d = await SESSION.get(["nvf_tray_jobs", "nvf_tray_batches", "nvf_tray_done"]);
    (d.nvf_tray_jobs || []).forEach((id) => WATCHED_JOBS.add(String(id)));
    (d.nvf_tray_batches || []).forEach((id) => WATCHED_BATCHES.add(String(id)));
    (d.nvf_tray_done || []).forEach((id) => HANDED_OFF.add(String(id)));
    if (WATCHED_JOBS.size || WATCHED_BATCHES.size) ensureTrayPoll();
  } catch (_) {}
}
hydrateTrayState();

function sanitizeTrayFilename(raw) {
  const parts = String(raw || "video.mp4")
    .replace(/\\/g, "/")
    .split("/")
    .map((seg) => seg.replace(/[<>:"|?*\x00-\x1f]/g, "_").replace(/^\.+|\.+$/g, "").trim())
    .filter((seg) => seg && seg !== "." && seg !== "..");
  if (!parts.length) return "video.mp4";
  const base = parts[parts.length - 1];
  return parts.length > 1 ? parts.slice(-2).join("/") : base;
}

function downloadViaBrowser(opts) {
  return new Promise((resolve, reject) => {
    try {
      const maybe = chrome.downloads.download(opts, (dlId) => {
        if (chrome.runtime && chrome.runtime.lastError) {
          reject(new Error(chrome.runtime.lastError.message || "download error"));
        } else if (typeof dlId === "number") {
          resolve(dlId);
        } else {
          reject(new Error("download not started"));
        }
      });
      if (maybe && typeof maybe.then === "function") {
        maybe.then((id) => { if (typeof id === "number") resolve(id); }, reject);
      }
    } catch (e) {
      reject(e);
    }
  });
}

async function handoffJobToTray(jobId) {
  await hydrateTrayState();
  const id = String(jobId || "");
  if (!id || HANDED_OFF.has(id)) return;
  HANDED_OFF.add(id);
  if (HANDED_OFF.size > 400) HANDED_OFF.delete(HANDED_OFF.values().next().value);
  persistTrayState();
  if (!chrome.downloads || typeof chrome.downloads.download !== "function") return;
  const cfg = await getConfig();
  if (cfg && cfg.browser_history === false) return;
  const r = await fetchJson(SERVER + "/handoff", {
    method: "POST",
    headers: HDRS,
    body: JSON.stringify({ job_id: id })
  }, 10000);
  if (!r.ok || !r.data || !Array.isArray(r.data.items)) {
    if (r && r.offline) { HANDED_OFF.delete(id); persistTrayState(); }
    return;
  }
  for (const it of r.data.items) {
    if (!it || !isHttp(it.url)) continue;
    const cleanName = sanitizeTrayFilename(it.filename || "NoeVFX/video.mp4");
    const bareName = cleanName.split("/").pop() || "video.mp4";
    const attempts = cleanName !== bareName ? [cleanName, bareName, null] : [bareName, null];
    let ok = false;
    for (const candidate of attempts) {
      try {
        const opts = { url: it.url, conflictAction: "uniquify", saveAs: false };
        if (candidate) opts.filename = candidate;
        await downloadViaBrowser(opts);
        ok = true;
        break;
      } catch (_) {}
    }
    if (!ok && it.token) {
      fetchJson(SERVER + "/handoff/restore", {
        method: "POST",
        headers: HDRS,
        body: JSON.stringify({ token: it.token })
      }, 5000).catch(() => {});
    }
  }
}

function inspectJobsForTray(jobs) {
  if (!Array.isArray(jobs)) return;
  let changed = false;
  for (const j of jobs) {
    if (!j || !j.id) continue;
    if (j.status === "done" && !j.import_app) {
      if (WATCHED_JOBS.delete(j.id)) changed = true;
      handoffJobToTray(j.id);
    } else if (j.status === "error" || j.status === "canceled") {
      if (WATCHED_JOBS.delete(j.id)) changed = true;
    }
  }
  if (changed) persistTrayState();
}

const TRAY_ALARM = "nvf-tray-poll";

async function pollTrayOnce() {
  await hydrateTrayState();
  if (!WATCHED_JOBS.size && !WATCHED_BATCHES.size) {
    if (trayTimer) { clearInterval(trayTimer); trayTimer = null; }
    try { if (chrome.alarms) chrome.alarms.clear(TRAY_ALARM); } catch (_) {}
    return;
  }
  if (WATCHED_JOBS.size) {
    const r = await fetchJson(SERVER + "/jobs", { headers: HDRS }, 5000);
    if (r.ok && r.data && Array.isArray(r.data.jobs)) {
      const known = new Set(r.data.jobs.map((j) => j.id));
      inspectJobsForTray(r.data.jobs);
      for (const jid of [...WATCHED_JOBS]) {
        if (!known.has(jid)) {
          const st = await fetchJson(SERVER + "/status?id=" + encodeURIComponent(jid), { headers: HDRS }, 4000);
          if (!st.ok || !st.data) { WATCHED_JOBS.delete(jid); persistTrayState(); }
          else inspectJobsForTray([st.data]);
        }
      }
    }
  }
  for (const bid of [...WATCHED_BATCHES]) {
    const br = await fetchJson(SERVER + "/batch?id=" + encodeURIComponent(bid), { headers: HDRS }, 5000);
    if (!br.ok || !br.data) { WATCHED_BATCHES.delete(bid); persistTrayState(); continue; }
    for (const it of br.data.items || []) {
      if (it && it.job_id && it.status === "done" && !it.import_app) handoffJobToTray(it.job_id);
    }
    if (br.data.finished) { WATCHED_BATCHES.delete(bid); persistTrayState(); }
  }
  if (!WATCHED_JOBS.size && !WATCHED_BATCHES.size) {
    if (trayTimer) { clearInterval(trayTimer); trayTimer = null; }
    try { if (chrome.alarms) chrome.alarms.clear(TRAY_ALARM); } catch (_) {}
  }
}

function ensureTrayPoll() {
  // Alarme MV3 garante o handoff para a bandeja mesmo se o Service Worker hibernar em downloads longos (>30 s)
  try {
    if (chrome.alarms) chrome.alarms.create(TRAY_ALARM, { periodInMinutes: 0.5 });
  } catch (_) {}
  if (trayTimer) return;
  trayTimer = setInterval(pollTrayOnce, 1400);
}

try {
  if (chrome.alarms && chrome.alarms.onAlarm) {
    chrome.alarms.onAlarm.addListener((al) => {
      if (al && al.name === TRAY_ALARM) pollTrayOnce();
    });
  }
} catch (_) {}

function watchJobForTray(jobId) {
  if (!jobId) return;
  WATCHED_JOBS.add(String(jobId));
  persistTrayState();
  ensureTrayPoll();
}

function watchBatchForTray(batchId) {
  if (!batchId) return;
  WATCHED_BATCHES.add(String(batchId));
  persistTrayState();
  ensureTrayPoll();
}

function wakeTabPill(tabId) {
  if (tabId == null || tabId < 0) return;
  try {
    chrome.tabs.sendMessage(tabId, { type: "JOBS_ACTIVE" }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
  } catch (_) {}
}

/* -------------------------------------------------------------- downloads - */
async function startDownload(payload, sender) {
  if (!payload || !isHttp(payload.url)) return { ok: false, error: "URL inválida" };
  const cfg = await getConfig();
  let tabId = sender && sender.tab ? sender.tab.id : undefined;
  if (tabId == null) {
    try {
      const [tb] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tb && tb.id != null) tabId = tb.id;
    } catch (_) {}
  }
  const tabUrl = (sender && sender.tab && isHttp(sender.tab.url)) ? sender.tab.url : "";
  const pageUrl = [payload.pageUrl, tabUrl].find(isHttp) || "";
  if (tabId != null && !MEM.has(tabId)) { MEM.set(tabId, []); await hydrate(tabId); }
  const list = tabId != null ? listOf(tabId) : [];
  const best = isHttp(payload.fallbackStream) ? payload.fallbackStream : pickBestMediaStream(list, pageUrl);
  const useCookies = payload.useCookies !== false && cfg.use_cookies !== false;

  const primItem = findItem(payload.url);
  // Se o alvo for um iframe/embed diferente da página principal, ainda busca stream capturado daquele iframe/origem
  let scopedBest = "";
  if (!isHttp(payload.fallbackStream) && payload.url !== pageUrl) {
    try {
      const pOrig = new URL(payload.url).origin;
      const scoped = list.filter((x) => x && isHttp(x.url) && x.url !== payload.url && !x.pg &&
        ((x.ref && x.ref.startsWith(pOrig)) || new URL(x.url).origin === pOrig));
      scopedBest = pickBestMediaStream(scoped, payload.url);
    } catch (_) {}
  }
  const fallbackUrl = primItem && primItem.kind === "LinkedIn"
    ? (isHttp(primItem.fallbackStream) ? primItem.fallbackStream : "")
    : (isHttp(payload.fallbackStream) ? payload.fallbackStream : (payload.url === pageUrl ? best : scopedBest));
  const fbItem = fallbackUrl ? findItem(fallbackUrl) : null;
  const cookies = useCookies ? await cookieTxt([payload.url, fallbackUrl, pageUrl, payload.referer, tabUrl]) : "";

  const itemRef = (primItem && isHttp(primItem.ref) && primItem.ref !== payload.url) ? primItem.ref : "";
  const body = {
    url: payload.url,
    fallbackStream: fallbackUrl,
    // Referer: o do iframe que pediu aquele stream (se diferente da própria URL); senão o da página/pai
    referer: itemRef || (isHttp(payload.referer) ? payload.referer : pageUrl),
    fallbackReferer: (fbItem && fbItem.ref) || (scopedBest ? payload.url : ""),
    userAgent: navigator.userAgent,
    quality: QUALITIES.includes(payload.quality) ? payload.quality : (cfg.default_quality || "best"),
    title: String(payload.title || (tabId != null ? PAGE_TITLE.get(tabId) : "") || "").slice(0, 300),
    cookies,
    organizeBySite: !!cfg.organize_by_site,
    single: payload.single !== false
  };
  if (payload.live === true) body.live = true;   // live: gravação "infinita" — sem ela vira "Baixando 0%" eterno
  if (typeof payload.clipStart === "string" && payload.clipStart.trim()) body.clipStart = payload.clipStart.trim().slice(0, 24);
  if (typeof payload.clipEnd === "string" && payload.clipEnd.trim()) body.clipEnd = payload.clipEnd.trim().slice(0, 24);
  if (payload.linkedinManifest || (primItem && primItem.linkedinManifest)) body.linkedinManifest = payload.linkedinManifest || primItem.linkedinManifest;
  if (["mp3", "m4a", "wav", "flac", "opus"].includes(payload.audio_format)) body.audio_format = payload.audio_format;
  if (payload.target === "premiere" || payload.target === "aftereffects") body.target = payload.target;   // pasta do projeto aberto, em H.264
  else if (isExtPage(sender) && typeof payload.outDir === "string" && payload.outDir) body.outDir = payload.outDir.slice(0, 1024);  // "vários links": outra pasta
  if (isExtPage(sender) && payload.compat === true) body.compat = true;

  const r = await fetchJson(SERVER + "/download", {
    method: "POST",
    headers: HDRS,
    body: JSON.stringify(body)
  }, 15000);

  if (r.status === 403) return { ok: false, error: "forbidden" };
  if (!r.ok || !r.data || !r.data.job_id) {
    return { ok: false, error: (r.data && r.data.error) || "Servidor local offline" };
  }
  if (!body.target) {
    watchJobForTray(r.data.job_id);
    wakeTabPill(tabId);
  }
  return { ok: true, job_id: r.data.job_id, duplicate: !!r.data.duplicate, output_dir: r.data.output_dir || cfg.output_dir, project: r.data.project || "" };
}

/* Mensagens */
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string" || sender.id !== chrome.runtime.id) return;
  const fromExt = isExtPage(sender);
  const ownTab = sender && sender.tab ? sender.tab.id : null;
  const targetTab = (v) => {
    // content script só mexe na própria aba; popup/opções em qualquer uma
    if (fromExt) return Number.isInteger(v) ? v : null;
    return ownTab;
  };

  const run = async () => {
    switch (msg.type) {
      case "OPEN_COLLECTION": {
        const seed = msg.seed && typeof msg.seed === "object" ? msg.seed : {};
        const items = Array.isArray(seed.items) ? seed.items.filter(it => it && isHttp(it.url)).slice(0,500).map(it=>({url:it.url,title:String(it.title||"").slice(0,300),referer:isHttp(it.referer)?it.referer:"",fallbackStream:isHttp(it.fallbackStream)?it.fallbackStream:"",linkedinManifest:it.linkedinManifest})) : undefined;
        const id = crypto.randomUUID();
        await chrome.storage.session.set({["collection_seed_"+id]:{url:isHttp(seed.url)?seed.url:"",items,media:seed.media==="audio"?"audio":"video",quality:QUALITIES.includes(seed.quality)?seed.quality:"best"}});
        await chrome.tabs.create({url:chrome.runtime.getURL("batch.html?seed="+id)});
        return {ok:true};
      }
      case "COLLECTION_API": {
        if (!fromExt) return {ok:false};
        const method = msg.method === "GET" ? "GET" : "POST";
        const path = String(msg.path || "");
        if (!(method === "GET" ? /^\/(config|batch\?id=[a-f0-9]{16})$/ : /^\/(inspect|batch|batch\/cancel|pick-folder)$/).test(path)) return {ok:false};
        const body = msg.body && typeof msg.body === "object" ? {...msg.body} : {};
        if (path === "/inspect" || path === "/batch") {
          const cfg = await getConfig();
          const urls = path === "/inspect" ? [body.url] : (Array.isArray(body.items)?body.items.slice(0,500).map(it=>it.url):[]);
          body.cookies = cfg.use_cookies !== false ? await cookieTxt(urls.filter(isHttp)) : "";
          body.userAgent = navigator.userAgent;
        }
        try {
          const r = await fetchJson(SERVER+path,{method,headers:HDRS,...(method==="POST"?{body:JSON.stringify(body)}:{})},path==="/inspect"?100000:20000);
          if (r.ok && path === "/batch" && r.data && r.data.batch_id && !body.target) {
            watchBatchForTray(r.data.batch_id);
          }
          return {ok:r.ok,status:r.status,data:r.data};
        } catch (_) { return {ok:false,data:{error:"O app local não respondeu. Confira se está atualizado e em execução."}}; }
      }
      case "DOM_MEDIA_FOUND": {
        if (ownTab == null) return { ok: false };
        if (msg.thumb) setThumb(ownTab, msg.thumb, msg.title);
        // vindo de um iframe (player embutido): o Referer certo é o do iframe para sub-recursos, e o da página pai para o próprio iframe
        let frameRef = "";
        let parentRef = "";
        if (sender.frameId && isHttp(sender.url)) {
          frameRef = sender.url.slice(0, 2000);
          parentRef = isHttp(msg.parentRef) ? msg.parentRef.slice(0, 2000) : (sender.tab && isHttp(sender.tab.url) ? sender.tab.url.slice(0, 2000) : "");
        }
        if (Array.isArray(msg.items)) ingestBatch(ownTab, msg.items, frameRef, parentRef);
        return { ok: true, count: listOf(ownTab).length };
      }

      case "RELAY_TOAST": {
        if (ownTab == null) return { ok: false };
        return await new Promise((resolve) => {
          try {
            chrome.tabs.sendMessage(ownTab, {
              type: "SHOW_TOAST",
              text: String(msg.text || "").slice(0, 300),
              kind: String(msg.kind || "").slice(0, 20),
              ms: Number(msg.ms) || 4200,
              wakeJobs: !!msg.wakeJobs
            }, { frameId: 0 }, (r) => {
              if (chrome.runtime.lastError || !r || !r.ok) return resolve({ ok: false });
              resolve({ ok: true });
            });
          } catch (_) {
            resolve({ ok: false });
          }
        });
      }

      case "PAGE_THUMB": {
        if (ownTab != null) setThumb(ownTab, msg.thumb, msg.title);
        return { ok: true };
      }

      case "GET_TAB_STREAMS": {
        const tabId = targetTab(msg.tabId);
        if (tabId == null) return { ok: false };
        if (!MEM.has(tabId)) {
          MEM.set(tabId, []);
          await hydrate(tabId);
        }
        const pageThumb = THUMB.get(tabId) || "";
        return {
          ok: true,
          streams: withThumbs(tabId),
          thumb: pageThumb,
          title: PAGE_TITLE.get(tabId) || ""
        };
      }

      case "RESCAN_TAB": {
        const tabId = targetTab(msg.tabId);
        if (tabId == null) return { ok: false };
        const ask = (frameId) =>
          new Promise((resolve) => {
            const opts = frameId == null ? undefined : { frameId };
            try {
              chrome.tabs.sendMessage(tabId, { type: "RESCAN" }, opts, (r) => {
                if (chrome.runtime.lastError) return resolve(null);
                resolve(r || null);
              });
            } catch (_) {
              resolve(null);
            }
          });

        // Pede ao frame principal E acorda todos os iframes (players embutidos publicam via DOM_MEDIA_FOUND)
        let res = await ask(0);
        try {
          chrome.tabs.sendMessage(tabId, { type: "RESCAN_ALL" }, () => { void chrome.runtime.lastError; });
        } catch (_) {}
        if (!res || !res.ok || !(res.items && res.items.length)) {
          await new Promise((r) => setTimeout(r, 110));
        }

        if (res && Array.isArray(res.items)) {
          if (res.thumb) setThumb(tabId, res.thumb, res.title);
          ingestBatch(tabId, res.items, "");
        }
        return {
          ok: true,
          streams: withThumbs(tabId),
          added: res && res.items ? res.items.length : 0
        };
      }

      case "RESET_META": {                   // SPA trocou de vídeo/URL sem recarregar: limpa thumb/título da página mas mantém histórico rolante dos 10 últimos
        if (ownTab != null) {
          THUMB.delete(ownTab);
          PAGE_TITLE.delete(ownTab);
          // Rebaixa prioridade dos vídeos antigos para que o novo vídeo da URL atual entre sempre no topo
          listOf(ownTab).forEach((x) => { if ((x.pri || 0) > 1) x.pri = 1; });
          scheduleFlush(ownTab);
        }
        return { ok: true };
      }

      case "RESET_TAB": {                    // o content script pede para zerar a PRÓPRIA aba
        if (ownTab != null) clearTab(ownTab);
        return { ok: true };
      }

      case "CLEAR_TAB": {
        if (!fromExt) return { ok: false };
        const tabId = targetTab(msg.tabId);
        if (tabId != null) clearTab(tabId);
        return { ok: true };
      }

      case "GET_CONFIG":
        return { ok: true, config: await getConfig(!!msg.force), offline: !!CFG_ERR, forbidden: CFG_ERR === "Error: forbidden" };

      case "SAVE_CONFIG": {
        try {
          const patch = sanitizePatch(msg.patch, fromExt);
          const cfg = await saveConfig(patch);
          return { ok: true, config: cfg };
        } catch (e) {
          return { ok: false, error: String(e && e.message ? e.message : e) };
        }
      }

      case "OPEN_OPTIONS": {
        chrome.runtime.openOptionsPage();
        return { ok: true };
      }

      case "PICK_FOLDER": {
        if (!fromExt) return { ok: false, error: "forbidden" };
        try {
          const r = await fetchJson(SERVER + "/pick-folder", { method: "POST", headers: HDRS, body: "{}" }, 300000);
          return { ok: !!(r.data && r.data.path), path: (r.data && r.data.path) || "", error: (r.data && r.data.error) || "" };
        } catch (e) {
          return { ok: false, error: "Servidor local offline" };
        }
      }

      case "OPEN_FOLDER": {
        try {
          let folderPath = fromExt && typeof msg.path === "string" ? msg.path : "";
          if (!folderPath && typeof msg.jobId === "string" && msg.jobId) {
            // Content script pede pra abrir a pasta do job concluído: consulta o output_dir confiável no servidor
            const st = await fetchJson(SERVER + "/status?id=" + encodeURIComponent(msg.jobId), { headers: HDRS }, 4000);
            if (st.ok && st.data && typeof st.data.output_dir === "string") folderPath = st.data.output_dir;
          }
          const r = await fetchJson(SERVER + "/open-folder", {
            method: "POST",
            headers: HDRS,
            body: JSON.stringify({ path: folderPath })
          }, 8000);
          return { ok: r.ok, data: r.data };
        } catch (_) {
          return { ok: false };
        }
      }

      case "HEALTH": {
        try {
          return await health();
        } catch (e) {
          return { ok: false, error: String(e) };
        }
      }

      case "PIN_STREAM": {
        const u = pinStreamUrl(sender && sender.tab ? sender.tab.id : -1, msg.hash);
        return u ? { ok: true, url: u } : { ok: false };
      }

      case "UPDATE_CHECK": {
        try {
          const r = await fetchJson(SERVER + "/update/check" + (msg.force ? "?force=1" : ""), { headers: HDRS }, 20000);
          return r.ok ? { ok: true, ...r.data } : { ok: false, error: (r.data && r.data.error) || "" };
        } catch (e) {
          return { ok: false, error: "" };
        }
      }

      case "UPDATE_APPLY": {
        if (!fromExt) return { ok: false, error: "forbidden" };
        try {
          const r = await fetchJson(SERVER + "/update/apply", { method: "POST", headers: HDRS, body: "{}" }, 180000);
          return r.ok ? { ok: true, ...r.data } : { ok: false, error: (r.data && r.data.error) || "" };
        } catch (e) {
          return { ok: false, error: "" };
        }
      }

      case "DOWNLOAD":
        try {
          return await startDownload(msg, sender);
        } catch (e) {
          return { ok: false, error: String(e && e.message ? e.message : e) };
        }

      case "DOWNLOAD_MANY": {
        const urls = [...new Set(Array.isArray(msg.urls) ? msg.urls.filter(isHttp) : [])].slice(0, 30);
        const out = new Array(urls.length);
        let idx = 0;
        async function worker() {                       // 5 em paralelo: 30 links em série estouravam o timeout do content
          while (idx < urls.length) {
            const i = idx++;
            try {
              out[i] = await startDownload({
                url: urls[i],
                fallbackStream: "",                           // o fallback é do vídeo da página — repassar a todos faria um item baixar o vídeo de outro
                referer: msg.referer,
                quality: msg.quality,
                title: msg.title,
                pageUrl: msg.referer,
                single: false
              }, sender);
            } catch (e) {
              out[i] = { ok: false, error: String(e) };
            }
          }
        }
        await Promise.all(Array.from({ length: Math.min(5, urls.length) }, worker));
        return { ok: true, results: out,
                 queued: out.filter((x) => x && x.ok).length,
                 failed: out.filter((x) => !x || !x.ok).length };
      }

      case "STATUS": {
        try {
          const r = await fetchJson(SERVER + "/status?id=" + encodeURIComponent(String(msg.jobId || "")), { headers: HDRS }, 5000);
          if (r.ok && r.data) inspectJobsForTray([r.data]);
          return { ok: r.ok, data: r.data };
        } catch (_) {
          return { ok: false };
        }
      }

      case "JOBS": {
        try {
          const r = await fetchJson(SERVER + "/jobs", { headers: HDRS }, 5000);
          if (r.ok && r.data && Array.isArray(r.data.jobs)) inspectJobsForTray(r.data.jobs);
          return { ok: r.ok, data: r.data };
        } catch (_) {
          return { ok: false };
        }
      }

      case "CANCEL": {
        try {
          const cancelBody = { id: String(msg.jobId || ""), src: String(msg.src || "") };   // origem: forense no server.log
          if (typeof msg.save === "boolean") cancelBody.save = msg.save;
          const r = await fetchJson(SERVER + "/cancel", {
            method: "POST", headers: HDRS,
            body: JSON.stringify(cancelBody)
          }, 45000);                                        // parada gentil (q no ffmpeg) + resgate/remux podem levar alguns segundos
          return { ok: r.ok };
        } catch (_) {
          return { ok: false };
        }
      }

      case "THUMB": {
        if (!isHttp(msg.url)) return { ok: false };
        try {
          const u =
            SERVER + "/thumb?url=" + encodeURIComponent(msg.url) +
            "&referer=" + encodeURIComponent(isHttp(msg.referer) ? msg.referer : "") +
            "&ua=" + encodeURIComponent(navigator.userAgent);
          const ctl = new AbortController();                       // fetch puro não tinha timeout: socket mudo travava a fila de thumbs
          const tm = setTimeout(() => ctl.abort(), 12000);
          let r;
          try {
            r = await fetch(u, { headers: { "X-NoeVFX-Client": "1" }, cache: "force-cache", signal: ctl.signal });
          } finally {
            clearTimeout(tm);
          }
          if (!r.ok) return { ok: false };
          const buf = new Uint8Array(await r.arrayBuffer());
          let bin = "";
          const CHUNK = 0x8000;
          for (let i = 0; i < buf.length; i += CHUNK) {
            bin += String.fromCharCode.apply(null, buf.subarray(i, i + CHUNK));
          }
          return { ok: true, data: "data:image/jpeg;base64," + btoa(bin) };
        } catch (_) {
          return { ok: false };
        }
      }

      default:
        return { ok: false, error: "unknown" };
    }
  };

  run().then(sendResponse, (e) => sendResponse({ ok: false, error: String(e) }));
  return true;
});

/* ------------------------------------------------------------- menu extra - */
function isPlayerUrl(u) {
  try {
    const h = new URL(u).hostname;
    return /(^|\.)youtube\.com$|vimeo\.com|globoplay|globo\.com|dailymotion|twitch/.test(h);
  } catch (_) {
    return false;
  }
}

function buildMenus(fabEnabled) {
  const on = fabEnabled !== false;
  chrome.contextMenus.removeAll(() => {
    const ctx = ["page", "link", "video", "image"];
    chrome.contextMenus.create({
      id: "noevfx-download-best",
      title: t("menuBest"),
      contexts: ctx
    });
    chrome.contextMenus.create({
      id: "noevfx-download-all",
      title: t("menuAll"),
      contexts: ctx
    });
    chrome.contextMenus.create({ id: "noevfx-sep1", type: "separator", contexts: ctx });
    chrome.contextMenus.create({
      id: "noevfx-icon-on", type: "radio",
      title: t("menuIconOn"), checked: on, contexts: ctx
    });
    chrome.contextMenus.create({
      id: "noevfx-icon-off", type: "radio",
      title: t("menuIconOff"), checked: !on, contexts: ctx
    });
    chrome.contextMenus.create({ id: "noevfx-sep2", type: "separator", contexts: ctx });
    chrome.contextMenus.create({
      id: "noevfx-open-folder",
      title: t("menuOpenFolder"),
      contexts: ctx
    });
    chrome.contextMenus.create({
      id: "noevfx-options",
      title: t("menuOptions"),
      contexts: ["page", "action", "video", "link", "image"]
    });
  });
}

chrome.runtime.onInstalled.addListener((details) => {
  getConfig(true).then((c) => buildMenus(c.fab_enabled !== false)).catch(() => buildMenus(true));
  if (details.reason === "install") {
    chrome.storage.local.set({ onboarded: false });
    chrome.tabs.create({ url: "options.html?firstrun=1" }).catch(() => {});
  }
});
chrome.runtime.onStartup.addListener(() => {
  getConfig(true).then((c) => buildMenus(c.fab_enabled !== false)).catch(() => buildMenus(true));
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const id = String(info.menuItemId);
  const pageUrl = (tab && tab.url) || "";

  if (id === "noevfx-options") {
    chrome.runtime.openOptionsPage();
    return;
  }

  if (id === "noevfx-open-folder") {
    try {
      await fetchJson(SERVER + "/open-folder", {
        method: "POST", headers: HDRS, body: JSON.stringify({ path: "" })
      }, 8000);
    } catch (_) {}
    return;
  }

  if (id === "noevfx-icon-on" || id === "noevfx-icon-off") {
    try { await saveConfig({ fab_enabled: id === "noevfx-icon-on" }); } catch (_) {}
    return;
  }

  if (id === "noevfx-download-all") {
    const tabId = tab && tab.id;
    let urls = tabId != null ? listOf(tabId).map((x) => x.url).slice(0, 20) : [];
    if (isPlayerUrl(pageUrl) || !urls.length) {
      if (pageUrl.startsWith("http") && !urls.includes(pageUrl)) urls.unshift(pageUrl);
    }
    urls = [...new Set(urls)];
    if (!urls.length) return;
    for (const u of urls) {
      try {
        await startDownload({
          url: u,
          referer: pageUrl,
          title: (tab && tab.title) || "",
          quality: "best",
          pageUrl,
          single: false
        }, { tab });
      } catch (_) {}
    }
    return;
  }

  if (id !== "noevfx-download-best") return;
  const target = info.srcUrl || info.linkUrl || info.pageUrl || pageUrl;
  if (!/^https?:/i.test(target)) return;
  try {
    await startDownload({
      url: target,
      referer: pageUrl,
      title: (tab && tab.title) || "",
      quality: "best",
      pageUrl
    }, { tab });
  } catch (_) {}
});

/* Pré-carrega configuração quando o service worker acorda */
getConfig().catch(() => {});
