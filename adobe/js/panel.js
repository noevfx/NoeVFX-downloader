/* Noe VFX Downloader for Editors — lógica visual e auto-atualização do painel CEP.
   Compartilha o seletor de links e playlists (NVFCollection) com destino fixo no projeto Adobe. */
(function () {
  "use strict";

  const NVF = window.NVF;
  const info = document.getElementById("info");
  const ctxCard = document.getElementById("ctxCard");
  const ctxScope = document.getElementById("ctxScope");
  const ctxHint = document.getElementById("ctxHint");
  const hostName = document.getElementById("hostName");
  const appTxt = document.getElementById("app");
  const appPill = document.getElementById("appPill");
  const panelVer = document.getElementById("panelVer");
  const updBtn = document.getElementById("updBtn");
  const updPop = document.getElementById("upd");
  const updRot = document.getElementById("updRot");
  const updTxt = document.getElementById("updTxt");
  const updMini = document.getElementById("updMini");
  const bUpd = document.getElementById("bUpd");

  if (hostName && NVF && NVF.APP_NAME) {
    hostName.textContent = NVF.APP_NAME;
  }
  if (panelVer && NVF && NVF.VERSION) {
    panelVer.textContent = "v" + NVF.VERSION;
  }

  async function refreshProject() {
    const r = await NVF.api("GET", "/adobe/project?app=" + NVF.APP);
    const online = !!r.ok;

    if (appTxt) {
      appTxt.textContent = online ? "Online" : "Offline";
    }
    if (appPill) {
      appPill.className = "pilula " + (online ? "ok" : "err");
    }

    const ready = online && r.data && r.data.status === "ok";
    if (ctxCard) {
      ctxCard.className = "contexto" + (ready ? "" : " warn");
    }
    if (ctxScope) {
      ctxScope.className = "escopo" + (ready ? " sel" : "");
    }
    if (ctxHint) {
      ctxHint.textContent = ready ? "importa direto no bin" : "salve o projeto antes de importar";
    }
    if (info) {
      if (ready) {
        const projFile = String(r.data.project || "").split(/[\\/]/).pop();
        info.textContent = projFile;
        info.title = r.data.project || projFile;
      } else {
        info.textContent = (r.data && r.data.message) ||
          "Abra e salve o projeto. Confira se o app local está em execução.";
      }
    }
  }

  /* ---- auto-atualização pelo servidor local (GitHub Releases) ---- */
  let updInfo = null;
  let updBusy = false;

  function toggleUpdPop(open) {
    if (!updPop) return;
    updPop.classList.toggle("oculto", !open);
  }

  async function checkUpdates(manual) {
    if (updBusy) return;
    if (manual && updMini) {
      updRot.textContent = "Verificando…";
      updTxt.textContent = "Consultando o GitHub…";
      updMini.textContent = "";
      bUpd.classList.add("oculto");
      toggleUpdPop(true);
    }
    const r = await NVF.api("GET", "/update/check" + (manual ? "?force=1" : ""));
    if (!r.ok || !r.data) {
      if (manual) {
        updRot.textContent = "Atualização";
        updTxt.textContent = "Não foi possível consultar o GitHub agora.";
      }
      return;
    }
    const d = r.data;
    updInfo = d;
    if (d.newer) {
      updRot.textContent = "Nova versão v" + d.latest + " (sua: v" + (d.current || NVF.VERSION) + ")";
      updTxt.textContent = d.can_apply
        ? "Atualização pronta para instalar no app e neste painel."
        : "Nova versão disponível em GitHub Releases.";
      updMini.textContent = "";
      bUpd.classList.toggle("oculto", !d.can_apply);
      bUpd.disabled = false;
      bUpd.textContent = "Atualizar agora";
      if (updBtn) {
        updBtn.classList.remove("oculto");
        updBtn.title = updRot.textContent;
      }
      if (manual) toggleUpdPop(true);
    } else if (manual) {
      updRot.textContent = "Atualizado";
      updTxt.textContent = "Você já está na versão mais recente (v" + (d.current || NVF.VERSION) + ").";
      updMini.textContent = "";
      bUpd.classList.add("oculto");
      toggleUpdPop(true);
    }
  }

  if (updBtn) {
    updBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      toggleUpdPop(updPop.classList.contains("oculto"));
    });
  }
  if (panelVer) {
    panelVer.addEventListener("click", (ev) => {
      ev.stopPropagation();
      checkUpdates(true);
    });
  }
  if (bUpd) {
    bUpd.addEventListener("click", async () => {
      if (updBusy || !updInfo || !updInfo.can_apply) return;
      updBusy = true;
      bUpd.disabled = true;
      bUpd.textContent = "Atualizando…";
      updMini.textContent = "Baixando pacote e conferindo SHA-256…";
      const r = await NVF.api("POST", "/update/apply", {});
      updBusy = false;
      if (r.ok && r.data && r.data.ok) {
        const nextVer = r.data.version || updInfo.latest;
        updTxt.textContent = "Atualizado para v" + nextVer + "!";
        updMini.textContent = "Reiniciando o servidor local…";
        bUpd.classList.add("oculto");
        for (let i = 0; i < 30; i++) {
          await new Promise((res) => setTimeout(res, 1000));
          const h = await NVF.api("GET", "/health");
          if (h.ok && h.data && h.data.version === nextVer) break;
        }
        location.reload();
      } else {
        bUpd.disabled = false;
        bUpd.textContent = "Tentar de novo";
        updMini.textContent = (r.data && r.data.error) || "Falha ao instalar atualização.";
      }
    });
  }
  document.addEventListener("click", (ev) => {
    if (updPop && !updPop.contains(ev.target) && ev.target !== updBtn && ev.target !== panelVer) {
      toggleUpdPop(false);
    }
  });

  NVFCollection.mount(document.getElementById("collection"), {
    api: NVF.api,
    editors: true,
    target: NVF.APP,
    viewMode: localStorage.getItem("nvf_panel_view_" + NVF.APP) || "compact",
    saveViewMode: (mode) => localStorage.setItem("nvf_panel_view_" + NVF.APP, mode),
    onViewMode: (mode) => document.body.classList.toggle("panel-compact", mode === "compact"),
    batchId: localStorage.getItem("nvf_batch_" + NVF.APP) || "",
    saveBatch: (id) => localStorage.setItem("nvf_batch_" + NVF.APP, id),
  });

  NVF.tick().then(refreshProject);
  setTimeout(() => checkUpdates(false), 1800);
  setInterval(refreshProject, 5000);
  setInterval(() => NVF.tick(refreshProject), 3000);
})();
