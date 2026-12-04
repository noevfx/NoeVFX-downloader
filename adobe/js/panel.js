/* Noe VFX Downloader for Editors — lógica visual do painel CEP.
   Compartilha o seletor de links e playlists (NVFCollection) com destino fixo no projeto Adobe. */
(function () {
  "use strict";

  const NVF = window.NVF;
  const info = document.getElementById("info");
  const ctxCard = document.getElementById("ctxCard");
  const hostName = document.getElementById("hostName");
  const appTxt = document.getElementById("app");
  const appPill = document.getElementById("appPill");
  const panelVer = document.getElementById("panelVer");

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
      appTxt.textContent = online ? "App online" : "Sem conexão";
    }
    if (appPill) {
      appPill.className = "srv-pill " + (online ? "ok" : "err");
    }

    const ready = online && r.data && r.data.status === "ok";
    if (ctxCard) {
      ctxCard.className = "ctx-card " + (ready ? "ok" : "warn");
    }
    if (info) {
      if (ready) {
        const projFile = String(r.data.project || "").split(/[\\/]/).pop();
        info.textContent = projFile;
      } else {
        info.textContent = (r.data && r.data.message) ||
          "Abra e salve o projeto. Confira se o app local está atualizado e em execução.";
      }
    }
  }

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

  refreshProject();
  setInterval(refreshProject, 5000);
  setInterval(() => NVF.tick(refreshProject), 3000);
})();
