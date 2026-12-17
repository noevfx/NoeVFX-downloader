/* Somente demos de mesma origem podem ajustar o próprio espaço no manual. */
(() => {
  const ping = (frame) => {
    try { frame.contentWindow && frame.contentWindow.postMessage({ type: "nvf-demo-ping" }, location.origin); } catch {}
  };
  window.addEventListener("message", event => {
    if (event.origin !== location.origin || !event.data || event.data.type !== "nvf-demo-height") return;
    const height = Number(event.data.height);
    if (!Number.isFinite(height) || height < 100 || height > 2600) return;
    for (const frame of document.querySelectorAll("iframe")) {
      if (frame.contentWindow !== event.source) continue;
      const cs = getComputedStyle(frame);
      const border = cs.boxSizing === "border-box"
        ? (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0)
        : 0;
      const next = Math.ceil(height + border);
      if (frame.dataset.nvfH === String(next)) return;
      frame.dataset.nvfH = String(next);
      frame.style.height = next + "px";
    }
  });
  const pingAll = () => {
    for (const frame of document.querySelectorAll("iframe")) {
      if (!frame.dataset.nvfBound) {
        frame.dataset.nvfBound = "1";
        frame.addEventListener("load", () => ping(frame));
      }
      ping(frame);
    }
  };
  pingAll();
  window.addEventListener("load", pingAll);
  setTimeout(() => { for (const f of document.querySelectorAll("iframe")) if (!f.dataset.nvfH) ping(f); }, 350);
  setTimeout(() => { for (const f of document.querySelectorAll("iframe")) if (!f.dataset.nvfH) ping(f); }, 1000);
})();
