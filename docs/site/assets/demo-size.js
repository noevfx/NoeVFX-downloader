(() => {
  let last = 0;
  let raf = 0;
  const measure = () => {
    raf = 0;
    const html = document.documentElement;
    const body = document.body;
    if (!body) return;
    html.style.height = "auto";
    html.style.minHeight = "0";
    body.style.height = "auto";
    body.style.minHeight = "0";
    const style = getComputedStyle(body);
    const mt = parseFloat(style.marginTop) || 0;
    const mb = parseFloat(style.marginBottom) || 0;
    const h = Math.ceil(body.getBoundingClientRect().height + mt + mb);
    if (!Number.isFinite(h) || h < 80 || h > 2600) return;
    if (h === last) return;
    last = h;
    try {
      parent.postMessage({ type: "nvf-demo-height", height: h }, location.origin);
    } catch {}
  };
  const schedule = () => {
    if (!raf) raf = requestAnimationFrame(measure);
  };
  window.addEventListener("message", event => {
    if (event.origin === location.origin && event.data && event.data.type === "nvf-demo-ping") {
      last = 0;
      schedule();
    }
  });
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(schedule).observe(document.body);
  }
  window.addEventListener("load", schedule);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(schedule);
  }
  schedule();
})();
