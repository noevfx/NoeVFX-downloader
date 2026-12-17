(() => {
  const p = document.querySelector(".panel");
  const fab = document.querySelector(".demo-fab");
  const status = document.querySelector(".demo-status");
  if (fab && p) {
    fab.onclick = () => {
      p.style.display = p.style.display === "none" ? "block" : "none";
      fab.setAttribute("aria-expanded", String(p.style.display !== "none"));
    };
  }
  document.querySelectorAll("[data-target]").forEach(button => {
    button.onclick = () => {
      parent.postMessage({ type: "nvf-demo-send", app: button.dataset.target }, location.origin);
      if (status) {
        const q = document.querySelector("[data-quality]");
        const label = q && q.selectedOptions[0] ? q.selectedOptions[0].textContent : "";
        status.textContent = "Exemplo: envio ao " + (button.dataset.target === "premiere" ? "Premiere" : "After Effects") + (label ? " · " + label : "");
      }
    };
  });
  const qBtn = document.querySelector("[data-q]");
  if (qBtn) {
    qBtn.onclick = () => {
      const box = document.querySelector("[data-clip-box]");
      const cs = box && !box.hidden ? (document.querySelector("[data-clip-start]")?.value || "").trim() : "";
      const ce = box && !box.hidden ? (document.querySelector("[data-clip-end]")?.value || "").trim() : "";
      if (status) status.textContent = (cs || ce)
        ? `Demonstração: baixar trecho (${cs || "00:00"}–${ce || "fim"}). Nenhum download é iniciado.`
        : "Demonstração: baixar somente o vídeo atual. Nenhum download é iniciado.";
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
  const cTgl = document.querySelector("[data-clip-tgl]");
  const cBox = document.querySelector("[data-clip-box]");
  if (cTgl && cBox) {
    cTgl.onclick = () => { cBox.hidden = !cBox.hidden; cTgl.classList.toggle("on", !cBox.hidden); };
    const clr = cBox.querySelector("[data-clip-clr]");
    if (clr) clr.onclick = () => { cBox.querySelector("[data-clip-start]").value = ""; cBox.querySelector("[data-clip-end]").value = ""; };
  }
  const aBtn = document.querySelector("[data-audio]");
  if (aBtn) aBtn.onclick = () => { location.href = "batch-demo.html?mode=audio"; };
  document.querySelectorAll(".all-btn").forEach(button => {
    button.onclick = () => { location.href = "batch-demo.html?mode=video"; };
  });
})();
