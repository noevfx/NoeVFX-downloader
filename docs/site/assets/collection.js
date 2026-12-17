/* ==========================================================================
   Links e playlists: componente compartilhado pelo navegador e pelo painel CEP.
   Controles deslizantes (.c-chaves / .c-trilho / .c-marca-sel) idênticos ao A2R Link.
   ========================================================================== */
(function (global) {
  "use strict";

  const CB_SVG =
    '<span class="c-cb" aria-hidden="true">' +
      '<svg viewBox="0 0 14 14">' +
        '<path class="c-cb-check" d="M3 7.3l2.6 2.7L11 4.2"/>' +
        '<path class="c-cb-dash" d="M3.5 7h7"/>' +
      '</svg>' +
    '</span>';

  const ICO = {
    paste: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/></svg>',
    plus: '<svg viewBox="0 0 24 24" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
    type: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m10 9 5 3-5 3V9z"/></svg>',
    video: '<svg viewBox="0 0 24 24" aria-hidden="true"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2" ry="2"/></svg>',
    audio: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
    sliders: '<svg viewBox="0 0 24 24" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/></svg>',
    folder: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
    codec: '<svg viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
    send: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/></svg>',
    spark: '<svg viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
  };

  function extractLinks(text) {
    const values = String(text || "").match(/https?:\/\/[^\s<>"']+/gi) || [];
    return Array.from(
      new Set(
        values
          .map((s) => s.replace(/[),.;\]}]+$/, ""))
          .filter((s) => {
            try {
              const u = new URL(s);
              return /https?:/.test(u.protocol) && !!u.hostname;
            } catch (_) {
              return false;
            }
          })
      )
    );
  }

  function playlistUrl(value, includeWatch) {
    try {
      const u = new URL(value);
      if (/\.(m3u8|mpd|mp4|webm|mp3|m4a)$/i.test(u.pathname)) return "";
      if (
        /(^|\.)(youtube\.com|youtu\.be)$/.test(u.hostname) &&
        u.searchParams.has("list") &&
        (includeWatch || u.pathname === "/playlist")
      ) {
        return "https://www.youtube.com/playlist?list=" + encodeURIComponent(u.searchParams.get("list"));
      }
      return /\/(playlist|playlists|sets|showcase|album)\//i.test(u.pathname) ? value : "";
    } catch (_) {
      return "";
    }
  }

  const esc = (value) =>
    String(value == null ? "" : value).replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));

  function setTrackIndex(trackEl, count, idx) {
    if (!trackEl) return;
    trackEl.style.setProperty("--n", String(Math.max(1, count)));
    trackEl.style.setProperty("--idx", String(Math.max(0, idx)));
  }

  function mount(root, options) {
    const api = options.api;
    const forced = options.target || "";
    let entries = [];
    let sources = [];
    let batch = "";
    let busy = false;
    let submitting = false;
    let last = "";
    let config = {};
    let restored = false;
    let inspectionQueue = Promise.resolve();
    let revision = 0;
    let polling = false;
    let wasAdobe = false;

    const $ = (id) => root.querySelector('[data-c="' + id + '"]');

    root.classList.add("collection");
    if (forced) root.classList.add("c-adobe");

    const destOptions = options.editors
      ? [
          ["default", "Pasta"],
          ["custom", "Outra…"],
          ["premiere", "Premiere"],
          ["aftereffects", "After"],
        ]
      : [
          ["default", "Pasta padrão"],
          ["custom", "Outra pasta…"],
        ];

    root.innerHTML =
      '<div class="c-intro">' +
        '<h2>Escolha o que baixar.</h2>' +
        '<p>Um vídeo, vários links ou uma playlist. Você decide o que vem.</p>' +
      '</div>' +

      '<section class="c-card">' +
        '<div class="c-card-head">' +
          '<span class="c-sec-title">Links e playlists</span>' +
          '<div class="c-head-right">' +
            '<span class="c-conta" data-c="sourceBadge">0</span>' +
            '<div data-c="viewBar" class="c-trilho c-trilho-mini" style="--n:2;--idx:0" ' + (forced ? "" : "hidden") + '>' +
              '<span class="c-marca-sel"></span>' +
              '<button type="button" class="c-lado ativo" data-c="viewCompact">Compacto</button>' +
              '<button type="button" class="c-lado" data-c="viewFull">Completo</button>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<textarea data-c="links" rows="2" spellcheck="false" placeholder="Cole um link ou a lista inteira do seu documento"></textarea>' +
        '<div class="c-input-actions">' +
          '<span data-c="sourceCount" class="c-muted">Cada colagem vira um item separado.</span>' +
          '<div class="c-dupla">' +
            '<button type="button" data-c="paste" class="c-secondary" title="Colar da área de transferência">' + ICO.paste + '<span>Colar</span></button>' +
            '<button type="button" data-c="add" class="c-secondary">' + ICO.plus + '<span>Adicionar</span></button>' +
          '</div>' +
        '</div>' +
      '</section>' +

      '<section class="c-chaves">' +
        '<div class="c-chave">' +
          '<span class="c-cat">' + ICO.type + '<span>Tipo</span></span>' +
          '<div class="c-trilho" data-c="mediaTrack" style="--n:2;--idx:0" role="radiogroup" aria-label="Tipo de mídia">' +
            '<span class="c-marca-sel"></span>' +
            '<button type="button" class="c-lado ativo" data-c="video" aria-pressed="true">' + ICO.video + '<span>Vídeo</span></button>' +
            '<button type="button" class="c-lado" data-c="audio" aria-pressed="false">' + ICO.audio + '<span>Só áudio</span></button>' +
          '</div>' +
        '</div>' +

        '<div class="c-chave">' +
          '<span class="c-cat">' + ICO.sliders + '<span data-c="formatLabel">Qualidade</span></span>' +
          '<div class="c-trilho" data-c="formatTrack" role="radiogroup"></div>' +
          '<select data-c="format" hidden></select>' +
        '</div>' +

        '<div class="c-chave" data-c="destination">' +
          '<span class="c-cat">' + ICO.folder + '<span>Destino</span></span>' +
          '<div class="c-trilho" data-c="destTrack" style="--n:' + destOptions.length + ';--idx:0" role="radiogroup">' +
            '<span class="c-marca-sel"></span>' +
            destOptions.map(([val, lbl], i) =>
              '<button type="button" class="c-lado' + (i === 0 ? ' ativo' : '') + '" data-dest-val="' + val + '"><span>' + lbl + '</span></button>'
            ).join("") +
          '</div>' +
          '<select data-c="dest" hidden>' +
            destOptions.map(([val, lbl]) => '<option value="' + val + '">' + lbl + '</option>').join("") +
          '</select>' +
        '</div>' +

        '<div class="c-sub-row" data-c="destMeta">' +
          '<span class="c-faint" data-c="destInfo"></span>' +
          '<button data-c="pick" class="c-link" type="button" hidden>Escolher pasta…</button>' +
        '</div>' +

        '<div class="c-chave" data-c="compatRow">' +
          '<span class="c-cat">' + ICO.codec + '<span>Codec</span></span>' +
          '<div class="c-trilho" data-c="compatTrack" style="--n:2;--idx:0" role="radiogroup">' +
            '<span class="c-marca-sel"></span>' +
            '<button type="button" class="c-lado ativo" data-compat-val="0"><span>Original</span></button>' +
            '<button type="button" class="c-lado" data-compat-val="1"><span>H.264 (Editores)</span></button>' +
          '</div>' +
          '<input data-c="compat" type="checkbox" hidden />' +
        '</div>' +

        '<div class="c-chave c-clip-row" data-c="clipRow">' +
          '<span class="c-cat"><span>✂ Trecho</span></span>' +
          '<div class="c-clip-pair">' +
            '<input data-c="clipStart" type="text" placeholder="Início (00:00)" autocomplete="off" />' +
            '<span class="c-clip-sep">–</span>' +
            '<input data-c="clipEnd" type="text" placeholder="Fim (01:30)" autocomplete="off" />' +
          '</div>' +
        '</div>' +

        '<div data-c="audioHint" class="c-sub-row c-faint" hidden>' +
          '<span>MP3 é ideal para música e revisão; WAV preserva áudio sem compressão adicional.</span>' +
        '</div>' +
      '</section>' +

      '<button type="button" class="c-go" data-c="go" disabled>' +
        '<span class="c-sheen" aria-hidden="true"></span>' +
        ICO.send +
        '<span data-c="goTxt">Adicione os links para continuar</span>' +
        '<span class="c-tecla">Ctrl ↵</span>' +
      '</button>' +

      '<div data-c="message" role="status" aria-live="polite" class="c-message"></div>' +

      '<details data-c="review" class="c-review" open>' +
        '<summary>' +
          '<svg class="c-review-caret" viewBox="0 0 24 24" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>' +
          '<span data-c="reviewLabel">Conferir seleção</span>' +
          '<span class="c-conta" data-c="reviewCount">0</span>' +
        '</summary>' +
        '<div class="c-review-body">' +
          '<div data-c="sources" class="c-sources"></div>' +
          '<div class="c-selection-head">' +
            '<b data-c="heading">Sua seleção</b>' +
            '<span data-c="count" class="c-muted" aria-live="polite">Nenhum item</span>' +
          '</div>' +
          '<div class="c-selection-tools">' +
            '<label class="c-check-wrap">' +
              '<input type="checkbox" data-c="all" />' +
              CB_SVG +
              '<span>Selecionar todos</span>' +
            '</label>' +
            '<button type="button" data-c="clear" class="c-link">Limpar seleção</button>' +
          '</div>' +
          '<div data-c="entries" class="c-entries"></div>' +
        '</div>' +
      '</details>' +

      '<section class="c-run-card">' +
        '<div class="c-run-head">' +
          '<span class="c-sec-title">Detalhes do envio</span>' +
          '<span>' +
            '<button type="button" class="c-link" data-c="clearP" hidden>Limpar</button> ' +
            '<button type="button" class="c-link" data-c="cancel" hidden>Cancelar fila</button>' +
          '</span>' +
        '</div>' +
        '<div data-c="progress" class="c-progress"></div>' +
      '</section>';

    let media = options.media === "audio" ? "audio" : "video";
    let customDir = "";
    let compact = !!forced && options.viewMode !== "full";

    function syncCompatTrack() {
      const on = !!$("compat").checked;
      const tr = $("compatTrack");
      setTrackIndex(tr, 2, on ? 1 : 0);
      tr.querySelectorAll(".c-lado").forEach((b) => {
        b.classList.toggle("ativo", (b.getAttribute("data-compat-val") === "1") === on);
      });
      $("compatRow").classList.toggle("travada", !!$("compat").disabled);
    }

    function syncDestTrack() {
      const val = $("dest").value;
      const tr = $("destTrack");
      const btns = Array.from(tr.querySelectorAll("[data-dest-val]"));
      const idx = Math.max(0, btns.findIndex((b) => b.getAttribute("data-dest-val") === val));
      setTrackIndex(tr, btns.length, idx);
      btns.forEach((b, i) => b.classList.toggle("ativo", i === idx));
    }

    function viewMode(value, save) {
      compact = !!forced && value === "compact";
      root.classList.toggle("c-compact", compact);
      const vb = $("viewBar");
      if (vb) {
        setTrackIndex(vb, 2, compact ? 0 : 1);
        $("viewCompact").classList.toggle("ativo", compact);
        $("viewFull").classList.toggle("ativo", !compact);
      }
      $("review").open = !compact || entries.some((it) => it.collectionSource);
      if (save && options.saveViewMode) options.saveViewMode(compact ? "compact" : "full");
      if (options.onViewMode) options.onViewMode(compact ? "compact" : "full");
      summary();
    }

    if (forced) {
      $("destination").hidden = true;
      $("destMeta").hidden = true;
    }
    $("compatRow").hidden = !options.editors || !!forced;

    const target = () => forced || $("dest").value;

    function message(text, error) {
      $("message").textContent = text || "";
      $("message").classList.toggle("c-error", !!error);
    }

    function formats() {
      const previous = $("format").value;
      const audio = media === "audio";
      const adobe = /^(premiere|aftereffects)$/.test(target());
      const values = audio
        ? [
            ["mp3", "MP3"],
            ["m4a", "M4A"],
            ["wav", "WAV"],
            ...(!adobe ? [["flac", "FLAC"], ["opus", "Opus"]] : []),
          ]
        : [
            ["best", "Nativa"],
            ["1080", "1080p"],
            ["720", "720p"],
          ];

      $("format").innerHTML = values
        .map(([v, label]) => '<option value="' + v + '">' + label + "</option>")
        .join("");
      if (values.some((v) => v[0] === previous)) $("format").value = previous;
      else if (!audio && ["best", "1080", "720"].includes(options.quality)) $("format").value = options.quality;

      const cur = $("format").value;
      const curIdx = Math.max(0, values.findIndex((v) => v[0] === cur));
      const fTrack = $("formatTrack");
      fTrack.innerHTML =
        '<span class="c-marca-sel"></span>' +
        values
          .map(
            ([v, label], i) =>
              '<button type="button" class="c-lado' + (i === curIdx ? " ativo" : "") + '" data-fmt-val="' + v + '"><span>' + label + "</span></button>"
          )
          .join("");
      setTrackIndex(fTrack, values.length, curIdx);

      setTrackIndex($("mediaTrack"), 2, audio ? 1 : 0);
      $("video").classList.toggle("ativo", !audio);
      $("audio").classList.toggle("ativo", audio);
      $("video").setAttribute("aria-pressed", String(!audio));
      $("audio").setAttribute("aria-pressed", String(audio));

      $("formatLabel").textContent = audio ? "Formato" : "Qualidade";
      $("audioHint").hidden = !audio;
      $("compatRow").hidden = !options.editors || audio || !!forced;
      syncCompatTrack();
      summary();
    }

    function summary() {
      const selected = entries.filter((it) => it.selected && it.available !== false);
      const available = entries.filter((it) => it.available !== false);
      $("count").textContent = selected.length + " de " + entries.length + " selecionados";
      $("reviewCount").textContent = selected.length + "/" + entries.length;
      $("sourceBadge").textContent = String(sources.length);
      $("all").checked = available.length > 0 && selected.length === available.length;
      $("all").indeterminate = selected.length > 0 && selected.length < available.length;
      $("reviewLabel").textContent = "Conferir seleção";
      $("review").hidden = compact && !entries.length && !sources.length;
      root.classList.toggle("c-has-progress", !!$("progress").children.length);
      $("go").disabled = busy || submitting || !selected.length;

      const count = selected.length;
      const audio = media === "audio";
      const importing = /^(premiere|aftereffects)$/.test(target());
      const format = $("format").value;

      $("goTxt").textContent = submitting
        ? "Enviando a lista…"
        : busy
        ? "Lendo a playlist…"
        : !count
        ? "Selecione pelo menos um item"
        : (importing ? "Baixar e importar " : "Baixar ") +
          count + " " +
          (audio ? (count === 1 ? "áudio" : "áudios") : (count === 1 ? "vídeo" : "vídeos")) +
          (audio ? " · " + format.toUpperCase() : format === "best" ? " · Nativa" : " · " + format + "p");
    }

    function render() {
      if (!entries.some((it) => it.collectionSource)) $("heading").textContent = "Sua seleção";
      $("entries").innerHTML = entries
        .map((it, index) => {
          const unavail = it.available === false;
          const title = it.title && it.title !== it.url
            ? it.title
            : unavail
            ? "Item indisponível"
            : "Vídeo do link " + (index + 1);
          const sub = unavail ? "Indisponível · privado, removido ou sem acesso" : it.url;
          return (
            '<label class="c-entry c-check-wrap ' + (unavail ? "c-unavailable" : "") + '">' +
              '<input type="checkbox" data-index="' + index + '" ' +
                (it.selected ? "checked " : "") +
                (unavail ? "disabled" : "") + ' />' +
              CB_SVG +
              '<span class="c-number">' + String(index + 1).padStart(2, "0") + '</span>' +
              '<span class="c-entry-copy"><b>' + esc(title) + '</b><small>' + esc(sub) + '</small></span>' +
            '</label>'
          );
        })
        .join("");

      $("sources").innerHTML = sources
        .map((url, index) => (
          '<div class="c-source">' +
            '<span>' + esc(url) + '</span>' +
            (playlistUrl(url, true)
              ? '<button type="button" data-playlist="' + index + '" class="c-link">' +
                  (playlistUrl(url, false) ? "Ler playlist" : "Ver playlist deste vídeo") +
                '</button>'
              : '') +
            '<button type="button" class="c-source-rm" data-remove="' + index + '" aria-label="Remover link ' + (index + 1) + '">×</button>' +
          '</div>'
        ))
        .join("");

      $("sourceCount").textContent = sources.length
        ? sources.length + (sources.length === 1 ? " link pronto na seleção" : " links prontos na seleção")
        : "Cada colagem vira um item separado.";
      summary();
    }

    async function inspect(url) {
      if (busy) {
        message("Aguarde a leitura atual terminar.");
        return;
      }
      busy = true;
      const current = revision;
      summary();
      message("Lendo títulos e itens da playlist. Nenhum download foi iniciado.");
      $("review").hidden = false;
      $("review").open = true;
      try {
        const r = await api("POST", "/inspect", { url, referer: url });
        if (current !== revision) return;
        if (!r.ok) throw new Error((r.data && r.data.error) || "Não consegui ler a playlist. Tente novamente.");
        const retained = entries.filter(
          (it) => it.url !== url && playlistUrl(it.url, true) !== url && it.collectionSource !== url
        );
        const incoming = r.data.items || [];
        if (retained.length + incoming.length > 500) {
          throw new Error("Esta seleção ultrapassa 500 itens. Remova uma lista ou baixe em partes.");
        }
        entries = retained;
        incoming.forEach((it) =>
          entries.push(Object.assign({}, it, { selected: it.available !== false, collectionSource: url }))
        );
        $("heading").textContent = r.data.title || "Playlist";
        message(
          r.data.truncated
            ? "Esta leitura mostra os primeiros " + r.data.limit + " itens. Divida a playlist para acessar os demais."
            : "Playlist pronta. Marque o que quer baixar."
        );
      } catch (error) {
        message(error.message, true);
      } finally {
        busy = false;
        render();
      }
    }

    async function add(text) {
      const urls = extractLinks(text);
      $("links").value = "";
      $("add").disabled = true;
      message("");
      const fresh = urls.filter((url) => !sources.includes(url));
      if (!urls.length) {
        message("Cole um endereço completo começando com http:// ou https://.", true);
        return;
      }
      if (sources.length + fresh.length > 500) {
        message("Adicione no máximo 500 links por lista.", true);
        return;
      }
      for (const url of fresh) {
        sources.push(url);
        if (!playlistUrl(url, false)) {
          entries.push({ url, title: url, available: true, selected: true });
        }
      }
      render();
      for (const url of fresh.filter((u) => playlistUrl(u, false))) {
        inspectionQueue = inspectionQueue.then(() => inspect(playlistUrl(url, false)));
      }
      await inspectionQueue;
    }

    async function destination() {
      const d = target();
      syncDestTrack();
      $("pick").hidden = d !== "custom";
      $("destInfo").textContent = /^(premiere|aftereffects)$/.test(d)
        ? "Projeto aberto e salvo → importa em _Noe VFX Downloader"
        : d === "custom"
        ? customDir || "Escolha a pasta antes de começar."
        : config.output_dir || "Pasta padrão configurada no app local";
      $("compat").disabled = /^(premiere|aftereffects)$/.test(d);
      if ($("compat").disabled) $("compat").checked = true;
      else if (wasAdobe) $("compat").checked = config.compat_h264 === true;
      wasAdobe = $("compat").disabled;
      formats();
    }

    async function poll() {
      if (!batch || polling) return;
      polling = true;
      try {
        const r = await api("GET", "/batch?id=" + encodeURIComponent(batch));
        if (!r.ok) {
          if (r.status === 404) {
            batch = "";
            if (options.saveBatch) options.saveBatch("");
          }
          message((r.data && r.data.error) || "Sem conexão com o app local. Tentando novamente…", true);
          return;
        }
        $("cancel").hidden = !!r.data.finished;
        $("clearP").hidden = !(r.data.items || []).length;
        $("progress").innerHTML = (r.data.items || [])
          .map((it) => {
            const isErr = it.status === "error" || !!it.import_error;
            const isDone = it.status === "done" && !isErr && (!it.import_app || it.imported);
            const state =
              it.status === "pending"
                ? "Aguardando vaga na fila"
                : it.status === "queued"
                ? "Na fila"
                : it.status === "canceled"
                ? "Cancelado"
                : it.status === "error"
                ? it.error || "Falha no download"
                : it.status === "done"
                ? it.import_error
                  ? "Baixado, mas não importou: " + it.import_error
                  : it.import_app
                  ? it.imported
                    ? "Importado no projeto"
                    : "Baixado · aguardando importação no editor"
                  : "Concluído"
                : it.progress || "Baixando…";
            const tagCls = isErr ? "c-tag-err" : isDone ? "c-tag-ok" : "c-tag-busy";
            const tagLbl = isErr ? "ERR" : isDone ? "DONE" : "RUN";
            return (
              '<div class="c-result">' +
                '<span class="c-tag ' + tagCls + '">' + tagLbl + '</span>' +
                '<div class="c-result-body"><b>' + esc(it.title || it.url) + '</b><span>' + esc(state) + '</span></div>' +
              '</div>'
            );
          })
          .join("");
        summary();
        if (
          r.data.finished &&
          !(r.data.items || []).some((it) => it.status === "done" && it.import_app && !it.imported)
        ) {
          if (restored) {
            $("progress").innerHTML = "";
            $("clearP").hidden = true;
          }
          batch = "";
          if (options.saveBatch) options.saveBatch("");
        }
        restored = false;
      } finally {
        polling = false;
      }
    }

    $("links").addEventListener("paste", (event) => {
      const text = event.clipboardData && event.clipboardData.getData("text");
      if (text && extractLinks(text).length) {
        event.preventDefault();
        add(text);
      }
    });
    $("add").disabled = true;
    $("links").addEventListener("input", () => {
      $("add").disabled = !$("links").value.trim();
    });
    $("paste").addEventListener("click", async () => {
      try {
        if (navigator.clipboard && navigator.clipboard.readText) {
          const txt = await navigator.clipboard.readText();
          if (txt) { await add(txt); return; }
        }
      } catch (_) {}
      $("links").focus();
      try { document.execCommand("paste"); } catch (_) {}
    });
    if ($("viewCompact")) $("viewCompact").addEventListener("click", () => viewMode("compact", true));
    if ($("viewFull")) $("viewFull").addEventListener("click", () => viewMode("full", true));
    $("links").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        add(event.target.value);
      }
    });
    $("add").addEventListener("click", () => add($("links").value));
    $("sources").addEventListener("click", (event) => {
      const remove = event.target.closest("[data-remove]");
      const read = event.target.closest("[data-playlist]");
      if (remove) {
        revision++;
        const url = sources.splice(Number(remove.dataset.remove), 1)[0];
        entries = entries.filter((it) => it.url !== url && it.collectionSource !== playlistUrl(url, true));
        render();
      }
      if (read) {
        inspect(playlistUrl(sources[Number(read.dataset.playlist)], true));
      }
    });
    $("entries").addEventListener("change", (event) => {
      if (event.target.dataset.index !== undefined) {
        entries[Number(event.target.dataset.index)].selected = event.target.checked;
        summary();
      }
    });
    $("all").addEventListener("change", () => {
      entries.forEach((it) => {
        it.selected = it.available !== false && $("all").checked;
      });
      render();
    });
    $("clear").addEventListener("click", () => {
      entries.forEach((it) => {
        it.selected = false;
      });
      render();
    });
    $("video").addEventListener("click", () => {
      media = "video";
      formats();
    });
    $("audio").addEventListener("click", () => {
      media = "audio";
      formats();
    });
    $("formatTrack").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-fmt-val]");
      if (!btn) return;
      $("format").value = btn.getAttribute("data-fmt-val");
      const btns = Array.from($("formatTrack").querySelectorAll("[data-fmt-val]"));
      const idx = Math.max(0, btns.indexOf(btn));
      setTrackIndex($("formatTrack"), btns.length, idx);
      btns.forEach((b, i) => b.classList.toggle("ativo", i === idx));
      summary();
    });
    $("destTrack").addEventListener("click", async (ev) => {
      const btn = ev.target.closest("[data-dest-val]");
      if (!btn) return;
      const val = btn.getAttribute("data-dest-val");
      $("dest").value = val;
      await destination();
      if (val === "custom" && !customDir) {
        const r = await api("POST", "/pick-folder", {});
        if (r.ok && r.data && r.data.path) {
          customDir = r.data.path;
          destination();
        }
      }
    });
    $("compatTrack").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-compat-val]");
      if (!btn || $("compat").disabled) return;
      $("compat").checked = btn.getAttribute("data-compat-val") === "1";
      syncCompatTrack();
    });
    $("format").addEventListener("change", summary);
    $("dest").addEventListener("change", destination);
    $("pick").addEventListener("click", async () => {
      const r = await api("POST", "/pick-folder", {});
      if (r.ok && r.data.path) {
        customDir = r.data.path;
        destination();
      }
    });

    async function submitBatch() {
      if ($("links").value.trim()) {
        await add($("links").value);
        return;
      }
      const selected = entries.filter((it) => it.selected && it.available !== false);
      if (!selected.length || busy || submitting) return;
      if (target() === "custom" && !customDir) {
        message("Escolha a pasta de destino.", true);
        return;
      }
      submitting = true;
      summary();
      try {
        const useCompat = forced ? true : $("compat").checked;
        const cs = ($("clipStart") && $("clipStart").value || "").trim();
        const ce = ($("clipEnd") && $("clipEnd").value || "").trim();
        const r = await api("POST", "/batch", {
          items: selected.map((it) => ({
            url: it.url,
            title: it.title,
            fallbackStream: it.fallbackStream,
            referer: it.referer,
            linkedinManifest: it.linkedinManifest,
          })),
          quality: media === "audio" ? "audio" : $("format").value,
          audio_format: media === "audio" ? $("format").value : "m4a",
          target: /^(premiere|aftereffects)$/.test(target()) ? target() : "",
          outDir: target() === "custom" ? customDir : "",
          compat: useCompat,
          clipStart: cs,
          clipEnd: ce,
        });
        if (!r.ok) {
          throw new Error((r.data && r.data.error) || "Não consegui iniciar. Confira se o app local está atualizado.");
        }
        batch = r.data.batch_id;
        last = batch;
        if (options.saveBatch) options.saveBatch(batch);
        message("Lista enviada. Você pode fechar esta janela; o app local continua os downloads.");
        await poll();
      } catch (error) {
        message(error.message, true);
      } finally {
        submitting = false;
        summary();
      }
    }

    $("go").addEventListener("click", submitBatch);
    if (typeof document !== "undefined" && document.addEventListener) {
      document.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && !$("go").disabled) {
          ev.preventDefault();
          submitBatch();
        }
      });
    }

    $("cancel").addEventListener("click", async () => {
      await api("POST", "/batch/cancel", { id: batch });
      poll();
    });
    $("clearP").addEventListener("click", () => {
      batch = "";
      if (options.saveBatch) options.saveBatch("");
      $("progress").innerHTML = "";
      $("cancel").hidden = true;
      $("clearP").hidden = true;
      summary();
    });

    if (options.batchId) {
      batch = options.batchId;
      restored = true;
      poll();
    }
    if (options.items) {
      entries = options.items.map((it) => Object.assign({ available: true, selected: true }, it));
      render();
    }
    if (options.clipStart && $("clipStart")) $("clipStart").value = String(options.clipStart);
    if (options.clipEnd && $("clipEnd")) $("clipEnd").value = String(options.clipEnd);
    if (options.url) add(options.url);

    api("GET", "/config").then((r) => {
      if (!r.ok) {
        message((r.data && r.data.error) || "O app local não respondeu. Confira se está atualizado e em execução.", true);
        return;
      }
      config = r.data || {};
      $("compat").checked = forced ? true : config.compat_h264 === true;
      destination();
    });

    formats();
    render();
    viewMode(compact ? "compact" : "full", false);

    const timer = setInterval(poll, 2000);
    return {
      add,
      inspect,
      destroy: () => clearInterval(timer),
      getEntries: () => entries,
      getBatch: () => last,
    };
  }

  global.NVFCollection = { extractLinks, playlistUrl, mount };
  if (typeof module !== "undefined" && module.exports) module.exports = global.NVFCollection;
})(typeof window !== "undefined" ? window : globalThis);
