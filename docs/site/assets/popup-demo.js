(function(){
  "use strict";
  if(globalThis.__nvfI18n)globalThis.__nvfI18n.applyStatic();
  const $=id=>document.getElementById(id);
  $("srv").textContent="Online";$("srv").classList.add("on");
  $("destPath").textContent="Vídeos/NoeVFX";$("urlInput").value="https://www.youtube.com/watch?v=referencia&list=exemplo";
  $("sendRow").hidden=false;$("edPill").hidden=false;$("playlistBtn").hidden=false;
  $("streams").innerHTML='<div class="empty">Referência de movimento · vídeo atual<br><small>Dados de exemplo do manual</small></div>';
  $("countPill").textContent="1";$("status").textContent="Demonstração · sem downloads";
  const open=audio=>{location.href="batch-demo.html?mode="+(audio?"audio":"video");};
  $("audioBtn").onclick=()=>open(true);$("playlistBtn").onclick=()=>open(false);$("batchBtn").onclick=()=>open(false);$("allBtn").onclick=()=>open(false);
  document.querySelectorAll('[data-target]').forEach(button=>button.onclick=()=>{$("status").textContent="Exemplo: envio ao "+(button.dataset.target==="premiere"?"Premiere":"After Effects");});
  document.querySelector('[data-q]').onclick=()=>{$("status").textContent="Exemplo: só o vídeo atual · "+$("quickQuality").selectedOptions[0].textContent;};
  if($("clipToggle")&&$("clipBody")){
    $("clipToggle").onclick=()=>{const open=$("clipBody").hidden;$("clipBody").hidden=!open;$("clipToggle").classList.toggle("on",open);if($("clipCaret"))$("clipCaret").textContent=open?"▴":"▾";};
    if($("clipClearBtn"))$("clipClearBtn").onclick=()=>{$("clipStart").value="";$("clipEnd").value="";};
    if($("clipNowBtn"))$("clipNowBtn").onclick=()=>{$("clipStart").value="01:15";};
  }
  if($("qualTrack")){
    $("qualTrack").onclick=(e)=>{const b=e.target.closest("[data-qval]");if(!b)return;$("quickQuality").value=b.getAttribute("data-qval");const opts=[...$("qualTrack").querySelectorAll("[data-qval]")];const idx=Math.max(0,opts.indexOf(b));$("qualTrack").style.setProperty("--idx",String(idx));opts.forEach((o,i)=>o.classList.toggle("ativo",i===idx));};
  }
})();
