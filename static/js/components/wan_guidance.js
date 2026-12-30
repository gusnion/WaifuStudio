// Controles de Wan. La máscara está ligada al archivo, no al nombre de la imagen.
import { $, on, readFileBase64 } from "../dom.js";
import { translateText } from "../i18n.js";
import { openMaskPainter } from "./mask_painter.js";

const flags = {
  outfit_change: "video-outfit-change",
  preserve_pose: "video-preserve-pose",
  preserve_identity: "video-preserve-identity",
  fixed_camera: "video-fixed-camera",
};
let mask = null;
let restoringMask = false;

function isI2V() {
  return $("video-engine")?.value === "wan" && $("video-mode")?.value === "i2v";
}

function profileCfg() {
  return ["estandar", "calidad"].includes($("video-wan-preset")?.value) ? 4 : 1;
}

export function readWanGuidance() {
  const controls = {};
  if (!isI2V()) return controls;
  for (const [key, id] of Object.entries(flags)) {
    if ($(id)?.checked) controls[key] = true;
  }
  const strength = Number($("video-motion-strength")?.value || 100);
  if (strength !== 100) controls.motion_strength = strength;
  return controls;
}

export function wanRenderControls(first) {
  const controls = readWanGuidance();
  const cfg = Number($("video-wan-cfg")?.value || profileCfg());
  if (cfg !== profileCfg()) controls.wan_cfg = cfg;
  if (mask && isI2V() && mask.file === first) controls.motion_mask_b64 = mask.url;
  return controls;
}

export function updateWanGuidance() {
  const single = isI2V();
  for (const id of ["video-motion-options", "video-motion-strength-field", "video-motion-area"]) {
    $(id)?.classList.toggle("hidden", !single);
  }
  $("video-cfg-field")?.classList.toggle("hidden", $("video-engine")?.value !== "wan");
  const cfg = Number($("video-wan-cfg").value || profileCfg());
  $("video-cfg-value").textContent = cfg.toFixed(1);
  $("video-cfg-warning").classList.toggle("hidden", cfg !== 1);
  $("video-reset-cfg").disabled = cfg === profileCfg();
  const strength = Number($("video-motion-strength").value || 100);
  $("video-motion-value").textContent = strength + "%";
  $("video-reset-motion").disabled = strength === 100;
  $("video-outfit-tip").classList.toggle("hidden", !$("video-outfit-change").checked);
  const file = $("video-image")?.files?.[0];
  if (mask && mask.file !== file) mask = null;
  $("video-paint-motion").disabled = !file || restoringMask;
  $("video-clear-motion").classList.toggle("hidden", !mask);
  const preview = $("video-mask-preview");
  preview.classList.toggle("hidden", !mask);
  if (mask && preview.src !== mask.url) preview.src = mask.url;
  if (!mask) preview.removeAttribute("src");
}

export function setWanGuidance(params = {}) {
  mask = null;
  for (const [key, id] of Object.entries(flags)) $(id).checked = params[key] === true;
  $("video-wan-cfg").value = String(params.wan_cfg ?? profileCfg());
  $("video-motion-strength").value = String(params.motion_strength ?? 100);
  updateWanGuidance();
}

export async function restoreWanMask(name) {
  const file = $("video-image")?.files?.[0];
  if (!file || !name || !isI2V()) return;
  restoringMask = true;
  updateWanGuidance();
  try {
    const response = await fetch("/api/refs/" + encodeURIComponent(name));
    if (!response.ok) throw new Error();
    const url = "data:image/png;base64," + await readFileBase64(await response.blob());
    if (file === $("video-image")?.files?.[0]) mask = { file, url };
  } catch {
    throw new Error(translateText("No se pudo recuperar la máscara. Vuelve a pintar la zona."));
  } finally {
    restoringMask = false;
    updateWanGuidance();
  }
}

export function initWanGuidance() {
  setWanGuidance();
  const resetCfg = () => {
    $("video-wan-cfg").value = String(profileCfg());
    updateWanGuidance();
  };
  on("video-wan-preset", "change", resetCfg);
  on("video-reset-cfg", "click", resetCfg);
  on("video-reset-motion", "click", () => {
    $("video-motion-strength").value = "100";
    updateWanGuidance();
  });
  on("video-wan-cfg", "input", updateWanGuidance);
  on("video-motion-strength", "input", updateWanGuidance);
  on("video-outfit-change", "change", updateWanGuidance);
  on("video-clear-motion", "click", () => {
    mask = null;
    updateWanGuidance();
  });
  on("video-paint-motion", "click", () => {
    const file = $("video-image")?.files?.[0];
    if (!file || !isI2V()) return;
    openMaskPainter({
      imageUrl: $("video-image-preview-img").src,
      existingMaskUrl: mask?.url,
      onApply(url) {
        if (file !== $("video-image")?.files?.[0]) return;
        mask = url ? { file, url } : null;
        updateWanGuidance();
      },
    });
  });
}
