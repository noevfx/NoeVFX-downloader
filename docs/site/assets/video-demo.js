(() => {
  const p = document.querySelector(".panel");
  const fab = document.querySelector(".demo-fab");
  const closeBtn = document.querySelector("[data-x]");
  const status = document.querySelector(".demo-status");
  const setOpen = (open) => {
    if (!p) return;
    p.classList.toggle("is-open", open);
    p.style.display = open ? "block" : "none";
    if (fab) fab.setAttribute("aria-expanded", String(open));
  };
  if (fab && p) {
    fab.onclick = () => setOpen(p.style.display === "none");
  }
  if (closeBtn && p) {
    closeBtn.onclick = () => setOpen(false);
  }
  document.querySelectorAll("[data-target]").forEach(button => {
    button.onclick = () => {
      parent.postMessage({ type: "nvf-demo-send", app: button.dataset.target }, location.origin);
      if (status) {
        const q = document.querySelector("[data-quality]");
        const label = q && q.selectedOptions[0] ? q.selectedOptions[0].textContent : "";
        status.innerHTML = "<b>Exemplo:</b> envio ao " + (button.dataset.target === "premiere" ? "Premiere Pro" : "After Effects") + (label ? " · " + label : "");
      }
    };
  });
  const qBtn = document.querySelector("[data-q]");
  if (qBtn) {
    qBtn.onclick = () => {
      const box = document.querySelector("[data-clip-box]");
      const cs = box && !box.hidden ? (document.querySelector("[data-clip-start]")?.value || "").trim() : "";
      const ce = box && !box.hidden ? (document.querySelector("[data-clip-end]")?.value || "").trim() : "";
      if (status) {
        status.innerHTML = (cs || ce)
          ? `<b>Demonstração:</b> baixar trecho (${cs || "00:00"}–${ce || "fim"}). Nenhum download é iniciado.`
          : "<b>Demonstração:</b> baixar somente o vídeo atual. Nenhum download é iniciado.";
      }
    };
  }
  const qTrack = document.querySelector("[data-qtrack]");
  const qSel = document.querySelector("[data-quality]");
  if (qTrack && qSel) {
    qTrack.onclick = (e) => {
      const b = e.target.closest("[data-qopt]");
      if (!b) return;
      qSel.value = b.getAttribute("data-qopt");
      const opts = Array.from(qTrack.querySelectorAll("[data-qopt]"));
      const idx = Math.max(0, opts.indexOf(b));
      qTrack.style.setProperty("--idx", String(idx));
      opts.forEach((o, i) => o.classList.toggle("ativo", i === idx));
    };
  }
  const parseSec = (val) => {
    const parts = String(val || "").trim().split(":").map(Number);
    if (parts.some(Number.isNaN)) return 75;
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    return parts[0] || 0;
  };
  const fmtSec = (sec) => {
    const s = Math.max(0, Math.round(sec));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0");
  };
  const cTgl = document.querySelector("[data-clip-tgl]");
  const cBox = document.querySelector("[data-clip-box]");
  if (cTgl && cBox) {
    cTgl.onclick = () => {
      cBox.hidden = !cBox.hidden;
      cTgl.classList.toggle("on", !cBox.hidden);
    };
    const startEl = cBox.querySelector("[data-clip-start]");
    const endEl = cBox.querySelector("[data-clip-end]");
    cBox.querySelectorAll("[data-clip-add]").forEach(btn => {
      btn.onclick = () => {
        const base = parseSec(startEl?.value || "01:12");
        if (startEl && !startEl.value.trim()) startEl.value = fmtSec(base);
        if (endEl) endEl.value = fmtSec(base + Number(btn.dataset.clipAdd || 30));
      };
    });
    const clr = cBox.querySelector("[data-clip-clr]");
    if (clr) clr.onclick = () => {
      if (startEl) startEl.value = "";
      if (endEl) endEl.value = "";
    };
  }
  const aBtn = document.querySelector("[data-audio]");
  if (aBtn) aBtn.onclick = () => { location.href = "batch-demo.html?mode=audio"; };
  document.querySelectorAll(".all-btn").forEach(button => {
    button.onclick = () => { location.href = "batch-demo.html?mode=video"; };
  });
})();
