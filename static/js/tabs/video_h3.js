// WaifuStudio — Asistente de Prompt y Perfiles H3
// Qué hace: plantillas de movimiento, perfiles de resolución H3 y cálculo de frames.
// Qué no hace: no encola trabajos ni interactúa directamente con ComfyUI.
// Dependencias: static/js/state.js, static/js/dom.js y static/js/api.js.

import {
  state,
  VIDEO_FPS,
  H3_FPS,
  H3_FRAME_BASE,
  H3_FRAME_STEP,
  H3_PROMPT_TEMPLATE,
  H3_GUIDE_TEXT,
  H3_TEMPLATE_PORTRAIT,
  H3_TEMPLATE_WALK,
  H3_TEMPLATE_ACTION,
} from "../state.js";
import {
  $,
  on,
  setVideoStatus,
  writeClipboard,
  option,
  setSelectValue,
  readFileBase64,
} from "../dom.js";
import { api, postJson } from "../api.js";
import { translateText } from "../i18n-core.js";
import { applyVideoEngine } from "./video.js";

let h3PromptResetTimer = null;
let h3PromptStatusTimer = null;

const WAN_PROMPT_TEMPLATE = "medium shot, the character turns their head slowly toward the camera, hair sways gently, soft window light, static camera";
const WAN_TEMPLATE_PORTRAIT = "close-up shot, a girl slowly turns her head toward the camera, hair sways in a gentle breeze, soft window light, subtle smile, slow push-in";
const WAN_TEMPLATE_WALK = "full body shot, she walks slowly toward the camera, fabric and hair move naturally, gentle afternoon light, slight handheld camera movement";
const WAN_TEMPLATE_ACTION = "medium shot, the character turns and reaches forward, dynamic hair movement, cinematic rim lighting, slow orbit camera";
const WAN_GUIDE_TEXT = `Wan 2.2 prompt guide
Formula: subject + action + camera + environment + secondary motion.
Use 1-3 natural English sentences, not Danbooru tags.
Camera: static camera, slow push-in, slow pull-out, slow pan left/right, subtle handheld movement, slow orbit.
Action: turns head, smiles softly, walks toward camera, hair moves in the wind, blinks.
Keep one continuous shot; do not describe cuts.
Durations: 5, 8, 10, 12, 15 s. Output: Fast 432x768/768x432, Quality 512x896/896x512.`;

async function improveH3Prompt() {
  if (state.pendingH3Prompt) {
    return;
  }
  const area = $("video-prompt");
  const original = area.value;
  const text = original.trim();
  if (!text) {
    setH3PromptStatus("Escribe el prompt Wan para mejorarlo", true);
    area.focus();
    return;
  }
  const button = $("btn-h3-prompt");
  state.pendingH3Prompt = true;
  button.disabled = true;
  button.textContent = "Mejorando…";
  setH3PromptStatus("Generando…");
  if (h3PromptStatusTimer) {
    clearTimeout(h3PromptStatusTimer);
    h3PromptStatusTimer = null;
  }
  try {
    const ratingEl = $("rating");
    const focusEl = $("video-prompt-focus");
    const strengthEl = $("video-h3-prompt-strength");
    const mode = $("video-mode")?.value;
    const data = await postJson("/api/motion", {
      text,
      rating: (ratingEl && ratingEl.value) || "nsfw",
      focus: (focusEl && focusEl.value) || "movimiento",
      strength: (strengthEl && strengthEl.value) || "balanceado",
    });
    if (area.value !== original || mode !== $("video-mode")?.value) {
      button.textContent = translateText("Cancelado");
      setH3PromptStatus(translateText("Cancelado"));
      return;
    }
    area.value = data.motion_positive || "";
    button.textContent = "Listo ✓";
    setH3PromptStatus("Generado ✓");
    if (h3PromptStatusTimer) {
      clearTimeout(h3PromptStatusTimer);
    }
    h3PromptStatusTimer = setTimeout(() => {
      if (!state.pendingH3Prompt) {
        setH3PromptStatus("");
      }
    }, 2000);
  } catch (error) {
    button.textContent = "Error";
    setH3PromptStatus(error.message, true);
  } finally {
    state.pendingH3Prompt = false;
    button.disabled = false;
    if (h3PromptResetTimer) {
      clearTimeout(h3PromptResetTimer);
    }
    h3PromptResetTimer = setTimeout(() => {
      if (!state.pendingH3Prompt) {
        button.innerHTML = "<span>IA<br>PROMPT</span>";
      }
    }, 1600);
  }
}


function selectedH3Profile() {
  return (
    state.videoH3Profiles.find(
      (profile) => profile.id === $("video-h3-profile").value
    ) || null
  );
}

function h3FramesForSeconds(seconds) {
  const needed = Math.ceil(seconds * H3_FPS);
  if (needed <= H3_FRAME_BASE) {
    return H3_FRAME_BASE;
  }
  return (
    H3_FRAME_BASE +
    H3_FRAME_STEP * Math.ceil((needed - H3_FRAME_BASE) / H3_FRAME_STEP)
  );
}

function defaultH3Seconds() {
  const profile = state.videoH3Profiles.find((item) => item.id === "estandar" || item.id === "calidad");
  const recommended = (profile && profile.seconds_recomendados) || [];
  return recommended.length ? recommended[0] : state.videoH3Seconds[0] || 8;
}

function fillH3Sizes() {
  const select = $("video-h3-size");
  if (!select) return;
  const aspect = ($("video-h3-aspect") && $("video-h3-aspect").value) || "vertical";
  const previous = select.value;
  select.replaceChildren();
  const list = (state.videoH3Resolutions && state.videoH3Resolutions[aspect]) || [];
  for (const size of list) {
    const idUpper = (size.id || "").toUpperCase();
    const label = size.label ? `${idUpper} · ${size.label}` : `${idUpper} · ${size.width}×${size.height}`;
    select.appendChild(
      option(`${size.width}x${size.height}`, label)
    );
  }
  if (previous && Array.from(select.options).some((o) => o.value === previous)) {
    select.value = previous;
  } else {
    const hdOpt = Array.from(select.options).find((o) => o.textContent.startsWith("HD"));
    if (hdOpt) {
      select.value = hdOpt.value;
    }
  }
  updateH3Notes();
}

function selectedH3Size() {
  const el = $("video-h3-size");
  if (!el || !el.value) return null;
  const parts = el.value.split("x");
  const width = Number(parts[0]);
  const height = Number(parts[1]);
  return Number.isFinite(width) && Number.isFinite(height)
    ? { width, height }
    : null;
}

function updateH3Notes() {
  const profile = selectedH3Profile();
  const note = $("video-h3-profile-note");
  if (note) {
    if (!profile) {
      note.textContent = "Cargando perfiles…";
    } else {
      let desc = translateText(profile.note || "");
      if (profile.vram_hint) {
        desc += ` · ${translateText(profile.vram_hint)}`;
      }
      note.textContent = desc;
    }
  }

  const customPanel = $("video-custom-settings-panel");
  if (customPanel) {
    const isCustom = profile && profile.id === "personalizado";
    customPanel.classList.toggle("hidden", !isCustom);
  }

  const seconds = Number($("video-h3-seconds") ? $("video-h3-seconds").value : 8);
  const secondsInfo = $("video-h3-seconds-info");
  if (secondsInfo) {
    const isWan = $("video-engine")?.value === "wan";
    const frames = isWan ? wanFramesForSeconds(seconds) : h3FramesForSeconds(seconds);
    secondsInfo.textContent = Number.isFinite(seconds)
      ? `≈ ${seconds} s → ${frames} frames (${isWan ? VIDEO_FPS : H3_FPS} fps)`
      : "";
  }

  const size = selectedH3Size();
  const sizeInfo = $("video-h3-size-info");
  const vramWarning = $("video-h3-vram-warning");
  if (size) {
    const aspect = ($("video-h3-aspect") && $("video-h3-aspect").value) || "vertical";
    const list = (state.videoH3Resolutions && state.videoH3Resolutions[aspect]) || [];
    const found = list.find((item) => item.width === size.width && item.height === size.height);
    const vramHint = (found && found.vram_hint) || "12GB VRAM";
    if (sizeInfo) {
      sizeInfo.textContent = `${translateText(`Resolución nativa: ${size.width}×${size.height}`)} · ${translateText(vramHint)}`;
    }
    const isHighRes = found && ["fhd", "qhd", "2k"].includes(found.id);
    if (vramWarning) {
      if (isHighRes) {
        vramWarning.textContent = "⚠️ En GPUs de 12GB (como RTX 3060), esta resolución puede requerir >16GB VRAM y generar error Out Of Memory (OOM). Si ocurre, usa HD o reduce la duración.";
        vramWarning.classList.remove("hidden");
      } else {
        vramWarning.textContent = "";
        vramWarning.classList.add("hidden");
      }
    }
  } else if (sizeInfo) {
    sizeInfo.textContent = "";
  }
}

const PROFILE_COMPATIBLE_VARIANTS = {
  rapido: ["turbo4", "turbo8"],
  estandar: ["vdn8"],
  calidad: ["turbo4", "turbo8"],
  ultra: ["turbo4", "turbo8"],
  personalizado: ["turbo4", "turbo8", "vdn8"],
  ref2va: ["vdn8"],
  vdn: ["vdn8"],
  referencia: ["turbo4", "turbo8"],
  ligero: ["turbo4", "turbo8"],
};

function updateH3Variants() {
  const profileEl = $("video-h3-profile");
  const profile = profileEl ? profileEl.value : "estandar";
  const profileObj = (state.videoH3Profiles || []).find((p) => p.id === profile);
  const allowed =
    (profileObj && profileObj.compatible_variants) ||
    PROFILE_COMPATIBLE_VARIANTS[profile] ||
    ["turbo4", "turbo8"];
  const variantSelect = $("video-h3-variant");
  if (!variantSelect) return;
  const currentVal = variantSelect.value;
  variantSelect.replaceChildren();
  for (const variant of state.videoH3Variants || []) {
    if (allowed.includes(variant.id)) {
      variantSelect.appendChild(
        option(variant.id, translateText(`Pasos: ${variant.steps} (${variant.label})`))
      );
    }
  }
  if (allowed.includes(currentVal)) {
    variantSelect.value = currentVal;
  } else if (
    profileObj &&
    profileObj.default_variant &&
    allowed.includes(profileObj.default_variant)
  ) {
    variantSelect.value = profileObj.default_variant;
  } else if (profile === "estandar" || profile === "vdn" || profile === "ref2va") {
    variantSelect.value = "vdn8";
  } else if (allowed.length > 0) {
    variantSelect.value = allowed[0];
  }
}

function onH3ProfileChange() {
  const profile = $("video-h3-profile") ? $("video-h3-profile").value : "";
  const currentMode = $("video-mode") ? $("video-mode").value : "i2v";
  if (profile === "ref2va" && currentMode !== "ref2va" && currentMode !== "v2v") {
    setSelectValue($("video-mode"), "ref2va");
    applyVideoEngine();
  } else if (profile !== "ref2va" && (currentMode === "ref2va" || currentMode === "v2v")) {
    setSelectValue($("video-mode"), "i2v");
    applyVideoEngine();
  }
  updateH3Variants();
  updateH3Notes();
}

function wanFramesForSeconds(seconds) {
  const needed = Math.ceil(seconds * VIDEO_FPS);
  return needed + ((4 - ((needed - 1) % 4)) % 4);
}

function wanSecondsAllowed(seconds) {
  return $("video-engine")?.value === "wan" ? Number(seconds) <= 15 : true;
}

function fillH3Seconds() {
  const secondsSelect = $("video-h3-seconds");
  if (!secondsSelect) {
    return;
  }
  const current = secondsSelect.value;
  secondsSelect.replaceChildren();
  // Wan es el único motor visible y admite como máximo 15 s.
  for (const seconds of [5, 8, 10, 12, 15]) {
    secondsSelect.appendChild(option(String(seconds), `${seconds} s`));
  }
  if (current && [...secondsSelect.options].some((opt) => opt.value === current)) {
    secondsSelect.value = current;
  } else {
    setSelectValue(secondsSelect, String(defaultH3Seconds()));
  }
}

function updateH3SecondsAvailability() {
  const secondsSelect = $("video-h3-seconds");
  if (!secondsSelect) {
    return;
  }
  const mode = $("video-mode") ? $("video-mode").value : "i2v";
  const isRestricted = mode === "ref2va" || mode === "v2v";
  const allSeconds = [5, 8, 10, 12, 15];
  const currentVal = Number(secondsSelect.value);
  const targetSeconds = allSeconds;

  secondsSelect.replaceChildren();
  for (const seconds of targetSeconds) {
    secondsSelect.appendChild(option(String(seconds), `${seconds} s`));
  }

  if ([...secondsSelect.options].some((opt) => opt.value === String(currentVal))) {
    secondsSelect.value = String(currentVal);
  } else {
    setSelectValue(secondsSelect, String(defaultH3Seconds()));
  }
  updateH3Notes();
}

async function loadH3Profiles() {
  const data = await api("/api/video/h3_profiles");
  state.videoH3Profiles = data.items || data.profiles || [];
  state.videoH3Variants = data.variants || [];
  state.videoH3Seconds = data.seconds || [];
  state.videoH3Resolutions = data.resolutions || {};
  const profileSelect = $("video-h3-profile");
  profileSelect.replaceChildren();
  for (const profile of state.videoH3Profiles) {
    let label = translateText(profile.label || profile.id);
    if (profile.available === false) {
      label = profile.id === "vdn"
        ? translateText("VDN (8-Pasos VDN · Requiere Pesos)")
        : `${label} ${translateText("(No disponible)")}`;
    }
    const opt = option(profile.id, label);
    if (profile.available === false) {
      opt.title = translateText(profile.missing_reason || "Requiere pesos no instalados");
    }
    profileSelect.appendChild(opt);
  }
  setSelectValue(profileSelect, "estandar");
  updateH3Variants();
  fillH3Seconds();
  fillH3Sizes();
  const estandarProfile = (state.videoH3Profiles || []).find((p) => p.id === "estandar");
  const defaultVar = (estandarProfile && estandarProfile.default_variant) || "vdn8";
  setSelectValue($("video-h3-variant"), defaultVar);
  updateH3SecondsAvailability();
  updateH3Notes();
}


function setH3GuideStatus(text, isError = false) {
  const el = $("h3-guide-status");
  if (!el) {
    return;
  }
  el.textContent = text;
  el.classList.toggle("error", Boolean(isError));
}

function setH3PromptStatus(text, isError = false) {
  const el = $("h3-prompt-status");
  if (!el) {
    return;
  }
  el.textContent = text;
  el.classList.toggle("error", Boolean(isError));
}

function insertH3Template() {
  const area = $("video-prompt");
  if (!area) {
    return;
  }
  const current = area.value.replace(/\s+$/, "");
  area.value = current ? `${current}\n\n${WAN_PROMPT_TEMPLATE}` : WAN_PROMPT_TEMPLATE;
  area.focus();
  setH3GuideStatus("Plantilla Wan insertada");
}

async function copyH3Guide() {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(WAN_GUIDE_TEXT);
    } else {
      const area = document.createElement("textarea");
      area.value = WAN_GUIDE_TEXT;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setH3GuideStatus("Guía copiada");
  } catch (error) {
    setH3GuideStatus(error.message, true);
  }
}


function initVideoH3() {
  on("btn-h3-prompt", "click", improveH3Prompt);
  on("video-h3-profile", "change", onH3ProfileChange);
  on("video-h3-seconds", "change", updateH3Notes);
  on("video-h3-aspect", "change", fillH3Sizes);
  on("video-h3-size", "change", updateH3Notes);
  on("video-h3-encoder", "change", () => {
    const enc = $("video-h3-encoder") ? $("video-h3-encoder").value : "4b";
    const warn = $("video-h3-encoder-warning");
    if (warn) {
      warn.classList.toggle("hidden", enc !== "32b");
    }
  });
  on("video-h3-lora-strength", "input", () => {
    const slider = $("video-h3-lora-strength");
    const badge = $("video-h3-lora-strength-val");
    if (slider && badge) badge.textContent = Number(slider.value).toFixed(2);
  });
  on("video-h3-denoise", "input", () => {
    const slider = $("video-h3-denoise");
    const badge = $("video-h3-denoise-val");
    if (slider && badge) badge.textContent = Number(slider.value).toFixed(2);
  });
  on("btn-h3-insert-template", "click", insertH3Template);
  on("btn-h3-template-portrait", "click", () => {
    const area = $("video-prompt");
    if (area) {
      area.value = WAN_TEMPLATE_PORTRAIT;
      area.focus();
      setH3GuideStatus("Plantilla 'Retrato' insertada");
    }
  });
  on("btn-h3-template-walk", "click", () => {
    const area = $("video-prompt");
    if (area) {
      area.value = WAN_TEMPLATE_WALK;
      area.focus();
      setH3GuideStatus("Plantilla 'Caminata' insertada");
    }
  });
  on("btn-h3-template-action", "click", () => {
    const area = $("video-prompt");
    if (area) {
      area.value = WAN_TEMPLATE_ACTION;
      area.focus();
      setH3GuideStatus("Plantilla 'Acción' insertada");
    }
  });
  on("btn-h3-copy-guide", "click", copyH3Guide);
}

function updateVideoDurationInfo() {
  updateH3Notes();
}

export {
  improveH3Prompt,
  selectedH3Profile,
  h3FramesForSeconds,
  defaultH3Seconds,
  fillH3Sizes,
  fillH3Seconds,
  updateH3SecondsAvailability,
  selectedH3Size,
  updateH3Notes,
  updateH3Variants,
  updateVideoDurationInfo,
  onH3ProfileChange,
  loadH3Profiles,
  setH3GuideStatus,
  setH3PromptStatus,
  insertH3Template,
  copyH3Guide,
  initVideoH3,
};
