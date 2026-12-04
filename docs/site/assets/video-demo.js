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
      if (status) status.textContent = "Demonstração: baixar somente o vídeo atual. Nenhum download é iniciado.";
    };
  }
  const aBtn = document.querySelector("[data-audio]");
  if (aBtn) aBtn.onclick = () => { location.href = "batch-demo.html?mode=audio"; };
  document.querySelectorAll(".all-btn").forEach(button => {
    button.onclick = () => { location.href = "batch-demo.html?mode=video"; };
  });
})();
