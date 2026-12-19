// WaifuStudio — Pestaña de Generación de Imagen
// Qué hace: selección de checkpoint Anima, sliders de sampling, I2I y ejecución.
// Qué no hace: no procesa vídeo Wan/H3 ni tareas de inpainting del editor.
// Dependencias: static/js/state.js, static/js/dom.js y static/js/api.js.

import {
  state,
  STARTUP_DEFAULTS,
  LLM_STATUS_LABELS,
} from "../state.js";
import {
  $,
  on,
  setStatus,
  option,
  setSelectValue,
  readFileBase64,
  applyRandomSeed,
  setProgress,
  setVideoProgress,
} from "../dom.js";
import { api, postJson, putJson, pollJob, cancelJob, enqueueJobs } from "../api.js";
import { ensureCloudReadyForGenerate } from "../components/cloud_gpu.js";
import { ResolutionKit } from "../components/resolution_kit.js";
import {
  collectPromptZoneTags,
  applyZonesPayload,
  renderZoneEditor,
  resetPromptZones,
  flushPendingZoneInputs,
  updateGenerateState,
  composePrompt,
  mergeZonesText,
} from "../components/prompt_zones.js";
import {
  openPoseLibrary,
  registerPoseCallback,
  drawPoseSkeleton,
  poseToDataUrl,
  hasDetection,
} from "../components/pose_library.js";
import {
  readLorasPayload,
  applyLorasSelection,
  loadLoras,
  triggerLoraUpload,
  uploadLocalLora,
  openModelCard,
} from "../components/loras.js";
import { applyVideoEngine } from "./video.js";
import { fillEditorSizes } from "./editor.js";
import { attachReferenceFromUrl } from "../components/prompt_popover.js";
import { openOcSaveModal } from "../components/oc_picker.js";
import {
  selectedImageView,
  loadImageViewer,
  reloadImageViewerFirstPage,
} from "./image_viewer.js";
import {
  openVisionModal,
  closeVisionModal,
} from "../components/vision.js";
import {
  openPrepromptModal,
  closePrepromptModal,
} from "../components/preprompts.js";
import { openMaskPainter } from "../components/mask_painter.js";

let enhanceResetTimer = null;
let refObjectUrl = null;
let currentImageMaskB64 = null;

function setImageMask(dataUrl) {
  currentImageMaskB64 = dataUrl || null;
  const clearBtn = $("btn-image-mask-clear");
  const statusEl = $("image-mask-status");
  if (clearBtn) clearBtn.classList.toggle("hidden", !currentImageMaskB64);
  if (statusEl) statusEl.textContent = currentImageMaskB64 ? "Máscara lista" : "";
}
let imageResolutionKit = null;

// Guia de prompt: la fuente de verdad es app/registry.py::PROMPT_PROFILE_INFO,
// expuesta como `prompt_profile_info` en cada modelo de /api/models.
// Este fallback es neutro a proposito (sin tags ni Danbooru) para modelos sin info.
const NEUTRAL_PROMPT_INFO = {
  placeholder: "Describe la escena: sujeto, acción, entorno, estilo…",
  help: "Escribe la escena: el asistente la adapta al formato del modelo seleccionado.",
  legend_help:
    "Describe la escena: sujeto, estilo, entorno o acción. El asistente la adapta al formato del modelo seleccionado.",
  zones_help: "",
  prose_guide: "",
  zones_visible: null,
};

function isTagPromptProfile(profile) {
  const info = state.prompt_profile_info;
  if (info && info.profile === profile && typeof info.zones_visible === "boolean") {
    return info.zones_visible;
  }
  return profile === "anima" || profile === "animagine" || profile === "sdxl_tags";
}

function setPromptHelpText(id, text, fallbackText) {
  const el = $(id);
  if (!el) {
    return;
  }
  const value = text || fallbackText || "";
  if (el.classList.contains("btn-help")) {
    el.dataset.help = value;
    el.setAttribute("data-help", value);
  } else {
    el.textContent = value;
  }
}

function applyPromptGuide(info) {
  const guide = { ...NEUTRAL_PROMPT_INFO, ...(info || {}) };
  const showZones = isTagPromptProfile(state.prompt_profile);
  const promptGeneral = $("prompt-general");
  if (promptGeneral) {
    promptGeneral.placeholder = guide.placeholder || NEUTRAL_PROMPT_INFO.placeholder;
  }
  setPromptHelpText("enhance-hint", guide.help, NEUTRAL_PROMPT_INFO.help);
  setPromptHelpText("prompt-legend-help", guide.legend_help, NEUTRAL_PROMPT_INFO.legend_help);
  // Ayuda de zonas (solo tags) vs guia de prosa (solo natural).
  const zonesHelp = $("zones-legend-help");
  if (zonesHelp) {
    zonesHelp.classList.toggle("hidden", !showZones);
    if (showZones && guide.zones_help) {
      setPromptHelpText("zones-legend-help", guide.zones_help);
    }
  }
  const prose = $("prompt-prose-guide");
  if (prose) {
    const text = showZones ? "" : guide.prose_guide || "";
    prose.textContent = text;
    prose.classList.toggle("hidden", !text);
  }
}

async function loadParams() {
  const data = await api("/api/params");
  state.params = data;
  const sampler = $("sampler");
  sampler.replaceChildren();
  for (const name of data.samplers) {
    sampler.appendChild(option(name, name));
  }
  setSelectValue(sampler, data.default_sampler);
  const scheduler = $("scheduler");
  scheduler.replaceChildren();
  for (const name of data.schedulers) {
    scheduler.appendChild(option(name, name));
  }
  setSelectValue(scheduler, data.default_scheduler);
}

async function loadFormats() {
  const data = await api("/api/formats");
  state.formats = data.formats || [];
  state.formatsById = {};
  const select = $("size");
  select.replaceChildren();
  for (const format of state.formats) {
    state.formatsById[format.id] = format;
    select.appendChild(option(format.id, format.label));
  }
  select.appendChild(option("manual", "Manual"));
  if (state.formatsById[data.default]) {
    select.value = data.default;
  }
  applySizeSelection();
  fillEditorSizes();
}

function applySizeSelection() {
  const format = state.formatsById[$("size").value];
  if (format) {
    $("width").value = format.width;
    $("height").value = format.height;
    $("manual-size").classList.add("hidden");
    if (imageResolutionKit) {
      imageResolutionKit.syncFromDimensions(format.width, format.height);
    }
  } else {
    $("manual-size").classList.remove("hidden");
    if (imageResolutionKit) {
      imageResolutionKit.syncFromDimensions($("width").value, $("height").value);
    }
  }
}

function setSizeFromDefaults(width, height) {
  const match = state.formats.find(
    (format) => format.width === width && format.height === height
  );
  if (match) {
    $("size").value = match.id;
  } else if (width != null || height != null) {
    $("size").value = "manual";
    if (width != null) {
      $("width").value = width;
    }
    if (height != null) {
      $("height").value = height;
    }
  }
  applySizeSelection();
  if (imageResolutionKit && width != null && height != null) {
    imageResolutionKit.syncFromDimensions(width, height);
  }
}

function getModelBadgeLabel(model) {
  if (!model) {
    return "Sin clasificar";
  }
  const rawSubfamily = String(model.subfamily || "").trim().toLowerCase();
  const family = String(model.family || "").trim().toLowerCase();
  const subfamily = rawSubfamily && rawSubfamily !== "sin_clasificar" ? rawSubfamily : family;

  if (subfamily === "anima") {
    return "Anima";
  }
  if (subfamily === "illustrious") {
    return "SDXL Illustrious";
  }
  if (subfamily === "pony") {
    return "SDXL Pony";
  }
  if (subfamily === "noobai") {
    return "SDXL NoobAI";
  }
  if (subfamily === "sdxl_base" || subfamily === "sdxl") {
    return "SDXL";
  }
  if (subfamily === "wan") {
    return "Wan";
  }
  if (subfamily === "h3") {
    return "H3";
  }
  if (subfamily && subfamily !== "sin_clasificar") {
    return subfamily.charAt(0).toUpperCase() + subfamily.slice(1);
  }
  return "Sin clasificar";
}

function updateModelBadge(model) {
  const badge = $("model-family-badge");
  if (!badge) {
    return;
  }
  badge.textContent = getModelBadgeLabel(model);
}

async function refreshModelsCatalog() {
  const models = await api("/api/models?scan=1");
  state.models = models || [];
  const select = $("model");
  if (!select) {
    return;
  }
  const previous = select.value;
  select.replaceChildren();
  for (const model of state.models) {
    const badgeLabel = getModelBadgeLabel(model);
    const label = `[${badgeLabel}] ${model.display_name || model.id}`;
    select.appendChild(option(model.id, label));
  }
  if (previous && state.models.some((m) => m.id === previous)) {
    select.value = previous;
  }
  const currentModel = state.models.find((m) => m.id === select.value);
  updateModelBadge(currentModel);
}

async function loadModels() {
  state.models = await api("/api/models?scan=1");
  const select = $("model");
  select.replaceChildren();
  for (const model of state.models) {
    const badgeLabel = getModelBadgeLabel(model);
    const label = `[${badgeLabel}] ${model.display_name || model.id}`;
    select.appendChild(option(model.id, label));
  }
  if (state.models.length) {
    try {
      await applyModel(state.models[0].id);
    } catch (error) {
      setStatus(`Modelo: ${error.message}`, true);
      throw error;
    }
  } else {
    updateModelBadge(null);
  }
}

async function loadPrepromptOptions() {
  const family = state.family || "anima";
  const data = await api(`/api/preprompts?family=${encodeURIComponent(family)}`);
  state.customPreprompts = data.custom || [];
  const custom = new Set(state.customPreprompts);
  const select = $("preprompt");
  const previous = select.value;
  select.replaceChildren();
  for (const name of data.names || []) {
    select.appendChild(option(name, custom.has(name) ? `${name} (propio)` : name));
  }
  setSelectValue(select, previous);
  return data;
}


function currentPromptInputText() {
  const general = $("prompt-general") ? $("prompt-general").value.trim() : "";
  if (!isTagPromptProfile(state.prompt_profile)) return general;
  let zones = "";
  try {
    zones = String(composePrompt() || "").trim();
  } catch (_error) {
    zones = "";
  }
  return zones || general;
}

async function applyModel(modelId) {
  const model = state.models.find((item) => item.id === modelId);
  if (!model) {
    updateModelBadge(null);
    return;
  }
  updateModelBadge(model);
  state.family = model.family || "anima";
  state.subfamily = model.subfamily || "";
  state.prompt_profile =
    model.prompt_profile || (state.family === "anima" ? "anima" : "sdxl_tags");
  state.prompt_profile_info = model.prompt_profile_info || null;

  // 1. Placeholder, hint (#enhance-hint) y ayudas según el perfil del modelo
  const showZones = isTagPromptProfile(state.prompt_profile);
  applyPromptGuide(model.prompt_profile_info);

  // 2. Visibilidad de zonas de tags según el perfil
  const zonesCard = $("image-block-zones");
  if (zonesCard) {
    zonesCard.classList.toggle("hidden", !showZones);
  }
  const zonesSection = $("section-zones");
  if (zonesSection) {
    zonesSection.classList.toggle("hidden", !showZones);
  }

  // 3. Preprompt y opciones
  const data = await loadPrepromptOptions();
  const select = $("preprompt");
  if (model.preprompt && data.names.includes(model.preprompt)) {
    select.value = model.preprompt;
  } else if (!showZones && data.names.includes("ninguno")) {
    select.value = "ninguno";
  } else {
    select.value = data.default;
  }

  // 4. Defaults de generación
  const defaults = model.defaults || {};
  const hasDefaultSize = defaults.width != null && defaults.height != null;
  $("steps").value = defaults.steps != null ? defaults.steps : 30;
  $("cfg").value = defaults.cfg != null ? defaults.cfg : 6.0;
  setSelectValue($("sampler"), defaults.sampler_name || "euler");
  setSelectValue($("scheduler"), defaults.scheduler || "normal");
  setSizeFromDefaults(
    hasDefaultSize ? defaults.width : 1024,
    hasDefaultSize ? defaults.height : 1024
  );
  if ($("seed")) {
    $("seed").value = defaults.seed != null ? defaults.seed : 42;
  }
  await loadLoras();

  // 5. Negativo actualizado al cambiar de modelo
  state.negativeTouched = false;
  await refreshNegative();

  // 6. Estado del botón generar
  updateGenerateButtonState();
}

async function applyStartupDefaults() {
  const modelSelect = $("model");
  const hasModel = Array.from(modelSelect.options).some(
    (opt) => opt.value === STARTUP_DEFAULTS.model
  );
  if (hasModel) {
    modelSelect.value = STARTUP_DEFAULTS.model;
    await applyModel(STARTUP_DEFAULTS.model);
  }
  setSelectValue($("preprompt"), STARTUP_DEFAULTS.preprompt);
  $("rating").value = STARTUP_DEFAULTS.rating;
  $("steps").value = STARTUP_DEFAULTS.steps;
  $("cfg").value = STARTUP_DEFAULTS.cfg;
  setSelectValue($("sampler"), STARTUP_DEFAULTS.sampler);
  setSelectValue($("scheduler"), STARTUP_DEFAULTS.scheduler);
  setSizeFromDefaults(STARTUP_DEFAULTS.width, STARTUP_DEFAULTS.height);
  if ($("seed")) {
    $("seed").value = STARTUP_DEFAULTS.seed != null ? STARTUP_DEFAULTS.seed : 42;
  }
  const sizeSquare = $("size-square");
  if (sizeSquare) {
    if (sizeSquare.type === "radio" || sizeSquare.type === "checkbox") {
      sizeSquare.checked = true;
    } else {
      sizeSquare.value = "cuadro_hd";
    }
  }
  const imageSize = $("image-size");
  if (imageSize) {
    imageSize.value = "1024x1024";
  }
  state.negativeTouched = false;
  state.negativeBase = STARTUP_DEFAULTS.negative;
  $("negative").value = STARTUP_DEFAULTS.negative;
  try {
    await refreshNegative();
  } catch (error) {
    console.error("defaults: negativo dinamico no disponible", error);
  }
  $("video-engine").value = STARTUP_DEFAULTS.video_engine;
  applyVideoEngine();
}

function readBaseParams() {
  const toNumber = (id, fallback) => {
    const value = Number($(id).value);
    return Number.isFinite(value) ? value : fallback;
  };
  return {
    seed: Math.trunc(toNumber("seed", 42)),
    steps: Math.trunc(toNumber("steps", 20)),
    cfg: toNumber("cfg", 4),
    sampler_name: $("sampler").value || state.params.default_sampler,
    scheduler: $("scheduler").value || state.params.default_scheduler,
  };
}

function validSize(value) {
  return Number.isInteger(value) && value >= 64 && value <= 4096 && value % 8 === 0;
}

function readSizePayload() {
  const sizeId = $("size").value;
  if (sizeId && sizeId !== "manual") {
    return { size: sizeId };
  }
  return {
    width: Math.trunc(Number($("width").value)),
    height: Math.trunc(Number($("height").value)),
  };
}


async function refreshNegative() {
  if (state.negativeTouched) {
    return;
  }
  const preprompt =
    $("preprompt").value || (state.family === "sdxl" ? "sdxl_default" : "glossy");
  const family = state.family || "anima";
  const data = await api(
    `/api/negative?preprompt=${encodeURIComponent(preprompt)}&family=${encodeURIComponent(family)}`
  );
  state.negativeBase = data.negative || "";
  $("negative").value = state.negativeBase;
}

async function restoreNegative() {
  state.negativeTouched = false;
  try {
    await refreshNegative();
    setStatus("Negativo restaurado");
  } catch (error) {
    setStatus(error.message, true);
  }
}


async function refreshLlmStatus() {
  const el = $("llm-status");
  if (!el) {
    return;
  }
  el.classList.remove("is-ok", "is-warn", "is-off");
  let data = null;
  try {
    data = await api("/api/llm/status");
  } catch (_error) {
    data = null;
  }
  const state = data && typeof data.state === "string" ? data.state : "";
  const entry = LLM_STATUS_LABELS[state];
  el.textContent = entry ? entry[0] : "LLM: ?";
  if (entry) {
    el.classList.add(entry[1]);
  }
  const bits = [];
  if (data && data.detail) {
    bits.push(String(data.detail));
  }
  if (data && data.url) {
    bits.push(String(data.url));
  }
  el.title = bits.join(" · ");
}

async function enhancePrompt() {
  if (state.pendingEnhance) {
    return;
  }
  const generalField = $("prompt-general");
  const text = String(generalField.value || "").trim();
  if (!text) {
    setStatus("Escribe una descripción en el prompt general", true);
    generalField.focus();
    return;
  }
  const button = $("btn-enhance");
  state.pendingEnhance = true;
  button.disabled = true;
  button.textContent = "Generando…";
  setStatus("Generando prompt...");
  const startedAt = performance.now();
  try {
    const isTagProfile = isTagPromptProfile(state.prompt_profile);
    let data;
    if (isTagProfile) {
      data = await postJson("/api/prompt/enhance_zones", {
        text,
        strength: $("enhance-strength").value,
        rating: $("rating").value,
        tags: collectPromptZoneTags(),
        prompt_profile: state.prompt_profile,
      });
      applyZonesPayload(data.zones || []);
      renderZoneEditor();
    } else {
      data = await postJson("/api/enhance", {
        text,
        family: state.family,
        preprompt: $("preprompt") ? $("preprompt").value : "ninguno",
        strength: $("enhance-strength").value,
        rating: $("rating").value,
        prompt_profile: state.prompt_profile,
      });
      if (data && data.positive) {
        generalField.value = data.positive;
      }
    }
    const elapsedMs = performance.now() - startedAt;
    const negative = String(data.negative || "").trim();
    if (negative) {
      $("negative").value = negative;
      state.negativeTouched = false;
    }
    button.textContent = "Generado ✓";
    setStatus(`Prompt generado ✓ · ${(elapsedMs / 1000).toFixed(1)} s`);
  } catch (error) {
    button.textContent = "Error";
    setStatus(error.message, true);
  } finally {
    state.pendingEnhance = false;
    button.disabled = false;
    if (enhanceResetTimer) {
      clearTimeout(enhanceResetTimer);
    }
    enhanceResetTimer = setTimeout(() => {
      if (!state.pendingEnhance) {
        button.textContent = "Generar prompt";
      }
    }, 1600);
    refreshLlmStatus();
  }
}


async function startNewGeneration() {
  resetPromptZones();
  $("prompt-general").value = "";
  clearReference();
  await applyStartupDefaults();
  if (!state.seedRandom) {
    $("seed").value = $("seed").defaultValue || "42";
  }
  renderZoneEditor();
  setStatus("Nuevo: opciones por defecto");
}

function updateGenerateButtonState() {
  updateGenerateState();
  const btn = $("btn-generate");
  if (!btn) {
    return;
  }
  const showZones = isTagPromptProfile(state.prompt_profile);
  if (!showZones) {
    const text = ($("prompt-general")?.value || "").trim();
    if (state.activeJobsCount <= 0) {
      btn.disabled = !text;
    }
  }
}

function firstJobOutputUrl(job) {
  const out = (job && job.outputs && job.outputs[0]) || null;
  if (!out) return "";
  if (typeof out === "string") return out.startsWith("/") ? out : `/media/${job.gen_id}/${out}`;
  if (out.url) return out.url;
  if (out.name && job.gen_id) return `/media/${job.gen_id}/${out.name}`;
  return "";
}

async function captureLoraThumbnail(job) {
  const url = firstJobOutputUrl(job);
  if (!url || !state.loraSelection) return;
  for (const loraId of state.loraSelection.keys()) {
    const lora = state.loras.find((item) => item.id === loraId);
    if (!lora || lora.image) continue;
    try {
      await putJson(`/api/loras/${encodeURIComponent(loraId)}`, { image: url });
      lora.image = url;
    } catch (_error) {
      // La miniatura es opcional; no bloquea la generación.
    }
  }
}

async function generate() {
  flushPendingZoneInputs();
  let prompt = composePrompt();
  const showZones = isTagPromptProfile(state.prompt_profile);
  if (!showZones || !prompt) {
    const generalText = $("prompt-general") ? $("prompt-general").value.trim() : "";
    if (generalText && (!showZones || !prompt)) {
      prompt = generalText;
    }
  }
  if (!prompt) {
    updateGenerateButtonState();
    setStatus("El prompt no puede estar vacío", true);
    return;
  }
  const sizePayload = readSizePayload();
  if (
    sizePayload.width != null &&
    (!validSize(sizePayload.width) || !validSize(sizePayload.height))
  ) {
    setStatus("Medidas fuera de [64, 4096] o no múltiplos de 8", true);
    return;
  }
  applyRandomSeed();
  const btn = $("btn-generate");
  if (btn) btn.disabled = true;
  try {
    const payload = {
      model_id: $("model").value,
      prompt,
      negative: $("negative").value,
      preprompt: $("preprompt").value,
      rating: $("rating").value,
      loras: readLorasPayload(),
      params: readBaseParams(),
      ...sizePayload,
    };
    const batchEl = $("batch-size");
    const batchSize = batchEl ? Math.min(4, Math.max(1, Number(batchEl.value) || 1)) : 1;
    if (batchSize > 1) {
      payload.batch_size = batchSize;
    }
    const file = $("ref-image").files[0];
    if (file) {
      payload.ref_image_b64 = await readFileBase64(file);
      payload.strength = Number($("strength").value);
      if (currentImageMaskB64) {
        payload.mask_b64 = currentImageMaskB64;
      }
    }
    setStatus("Encolando...");
    await ensureCloudReadyForGenerate((msg) => setStatus(msg));
    const data = await postJson("/api/generate", payload);
    const ids = Array.isArray(data.job_ids) && data.job_ids.length ? data.job_ids : [data.job_id];
    reloadImageViewerFirstPage().catch(() => {});
    let lastPreviewJobId = null;
    let lastPreviewSeq = 0;
    await enqueueJobs(ids, {
      statusFn: setStatus,
      progressFn: (prog, jobId, status) => {
        setProgress(prog);
        if (jobId !== lastPreviewJobId) {
          lastPreviewJobId = jobId;
          lastPreviewSeq = 0;
        }
        const seq = Number(prog?.preview_seq || 0);
        if (status === "running" && seq > lastPreviewSeq && jobId) {
          lastPreviewSeq = seq;
          const img = $("image-preview-img");
          if (img) {
            img.src = `/api/jobs/${encodeURIComponent(jobId)}/preview?seq=${seq}`;
            img.classList.remove("hidden");
            $("image-preview-empty")?.classList.add("hidden");
            $("image-preview")?.classList.add("has-image");
          }
        }
      },
      onDone: (job) => {
        reloadImageViewerFirstPage().catch(() => {});
        captureLoraThumbnail(job).catch(() => {});
      },
    });
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    updateGenerateButtonState();
  }
}



async function applySavedReference(params) {
  const saved = params ? params.ref_image : null;
  const name = typeof saved === "string" ? saved.trim() : "";
  if (!name) {
    if ($("ref-image").files.length) {
      clearReference();
    }
    return;
  }
  try {
    await attachReferenceFromUrl(`/api/refs/${encodeURIComponent(name)}`, name);
  } catch (error) {
    clearReference();
    throw new Error(`referencia guardada no disponible (${error.message})`);
  }
  const strength = Number(params.strength);
  if (Number.isFinite(strength)) {
    const clamped = Math.max(0.05, Math.min(1, strength));
    $("strength").value = String(clamped);
    $("strength-value").textContent = clamped.toFixed(2);
  }
}

async function reuseGeneration(item) {
  if (!item) return;
  const params = item.params || {};
  const isOtherTask = Boolean(params.task === "upscale" || params.task === "editor");
  const isKnownModel = Boolean(
    item.model_id &&
    Array.isArray(state.models) &&
    state.models.some((model) => model.id === item.model_id)
  );
  const externalResult = isOtherTask || !isKnownModel;
  const sourceLabel = isOtherTask
    ? (params.task === "upscale" ? "Upscaler" : "Editor")
    : (params.task || item.model_id || "otra tarea");
  if (isKnownModel && item.model_id && $("model") && $("model").value !== item.model_id) {
    $("model").value = item.model_id;
    await applyModel(item.model_id);
  }
  const savedPrompt = String(item.prompt || "");
  if (savedPrompt) {
    const data = await postJson("/api/prompt/zones", { text: savedPrompt });
    applyZonesPayload(data.zones || [], { replace: true });
    if (!isTagPromptProfile(state.prompt_profile)) {
      $("prompt-general").value = savedPrompt;
      updateGenerateButtonState();
    }
  } else {
    resetPromptZones();
    renderZoneEditor();
  }
  if (typeof item.negative === "string") {
    $("negative").value = item.negative;
    state.negativeTouched = true;
  }
  if (typeof params.preprompt === "string") {
    setSelectValue($("preprompt"), params.preprompt);
  }
  if (params.rating === "sfw" || params.rating === "nsfw") {
    $("rating").value = params.rating;
  }
  if (params.seed != null) {
    $("seed").value = params.seed;
  }
  if (params.steps != null) {
    $("steps").value = params.steps;
  }
  if (params.cfg != null) {
    $("cfg").value = params.cfg;
  }
  setSelectValue($("sampler"), params.sampler_name);
  setSelectValue($("scheduler"), params.scheduler);
  if (params.width != null || params.height != null) {
    setSizeFromDefaults(params.width, params.height);
  }
  if (!externalResult) {
    applyLorasSelection(Array.isArray(params.loras) ? params.loras : []);
  }
  let warning = "";
  if (!isOtherTask) {
    try {
      await applySavedReference(params);
    } catch (error) {
      warning = error.message;
    }
  }
  // BUG-IMAGE-01: Usar general_prompt si es string; de lo contrario dejarlo vacío
  const promptGeneral = $("prompt-general");
  if (promptGeneral) {
    if (typeof params.general_prompt === "string" && params.general_prompt.trim()) {
      promptGeneral.value = params.general_prompt;
    } else if (savedPrompt) {
      promptGeneral.value = savedPrompt;
    } else {
      promptGeneral.value = "";
    }
  }
  if (warning) {
    setStatus(`Cargado #${item.id} · ${warning}`, true);
  } else if (externalResult) {
    setStatus(`Prompt heredado de ${sourceLabel} #${item.id}; el modelo de Imagen no cambia`);
  } else {
    setStatus(`Metadata heredada de #${item.id}: modelo, prompt y configuración`);
  }
}

function updateReferencePreview() {
  const file = $("ref-image").files[0];
  if (file && state.localFilesOriginalPaths) {
    const originalPath = file.path || file.webkitRelativePath || file.name;
    state.localFilesOriginalPaths.set(file.name, originalPath);
  }
  if (refObjectUrl) {
    URL.revokeObjectURL(refObjectUrl);
    refObjectUrl = null;
  }
  if (!file) {
    $("ref-thumb").removeAttribute("src");
    $("ref-preview").classList.add("hidden");
    const paintBtn = $("btn-image-mask-paint");
    if (paintBtn) paintBtn.disabled = true;
    setImageMask(null);
    return;
  }
  refObjectUrl = URL.createObjectURL(file);
  $("ref-thumb").src = refObjectUrl;
  $("ref-preview").classList.remove("hidden");
  const paintBtn = $("btn-image-mask-paint");
  if (paintBtn) paintBtn.disabled = false;
}

function clearReference() {
  $("ref-image").value = "";
  setImageMask(null);
  updateReferencePreview();
  setStatus("Referencia quitada");
}

const POSE_CLASS_TAGS = {
  "De pie": "standing",
  "Sentada": "sitting",
  "De rodillas": "kneeling",
  "De rodillas / a cuatro patas": "all fours, kneeling",
  "Tumbada boca abajo": "lying, on stomach",
  "Sentada de lado": "sitting, from side",
  "En cuclillas": "squatting",
  "Inclinada hacia delante": "bent forward",
  "Arqueada hacia atrás": "arched back",
  "Girada / torcida": "twisted torso",
  "De pie (coito)": "standing",
  "Cara cerca": "close-up",
  "Misionero": "missionary",
  "Por detrás (doggy)": "from behind, all fours",
  "Sentada (coito)": "sitting",
  "Sentada de espaldas": "sitting, from behind",
  "Encima (cowgirl)": "cowgirl position",
  "De lado": "lying, on side",
  "Sentada de frente": "sitting, front view",
  "Estilo cute": "cute pose",
  "Pecho juntado / escote marcado": "cleavage",
  "Sexy / explícita": "sexy pose",
};

const POSE_ANGLE_TAGS = {
  "Diagonal": "three-quarter view",
  "Frontal": "front view",
  "Desde arriba": "from above",
  "Desde abajo": "from below",
  "Lateral": "side view",
};

function formatPoseTagsForImage(pose) {
  if (!pose) return "";
  if (Array.isArray(pose.tags) && pose.tags.length) {
    return [...new Set(pose.tags)].join(", ");
  }
  const parts = [];
  if (pose.clase_es && POSE_CLASS_TAGS[pose.clase_es]) {
    parts.push(POSE_CLASS_TAGS[pose.clase_es]);
  }
  if (pose.angulo_es && POSE_ANGLE_TAGS[pose.angulo_es]) {
    parts.push(POSE_ANGLE_TAGS[pose.angulo_es]);
  }
  if (pose.clase_es && !parts.some((p) => p.includes(pose.clase_es.toLowerCase()))) {
    parts.push(pose.clase_es.toLowerCase());
  }
  if (pose.angulo_es && !parts.some((p) => p.includes(pose.angulo_es.toLowerCase()))) {
    parts.push(pose.angulo_es.toLowerCase());
  }
  return [...new Set(parts)].join(", ");
}

function applyPoseToImageTab(pose) {
  if (!pose) return;
  const tags = formatPoseTagsForImage(pose);

  // 1. C-34: Inserta etiquetas/clase/ángulo en el prompt general y zonas
  const promptGeneral = $("prompt-general");
  if (promptGeneral && tags) {
    const prev = promptGeneral.value.trim();
    promptGeneral.value = prev ? `${prev}, ${tags}` : tags;
  }
  if (isTagPromptProfile(state.prompt_profile) && tags) {
    mergeZonesText(tags).catch(() => {});
  }

  // 2. C-34: Muestra la miniatura del esqueleto
  const badge = $("image-pose-badge");
  const thumb = $("image-pose-thumb");
  const photo = $("image-pose-photo");
  const name = $("image-pose-name");
  const note = $("image-pose-note");
  if (badge) {
    badge.classList.remove("hidden");
    if (name) name.textContent = `Pose: ${pose.clase_es || "Pose"} · ${pose.angulo_es || ""}`;
    if (note) note.textContent = "Referencia visual de pose";
    const src = pose._imagesBase && pose.thumb ? `${pose._imagesBase}${pose.thumb}` : "";
    if (photo && src) {
      photo.src = src;
      photo.classList.remove("hidden");
      if (thumb) thumb.classList.add("hidden");
      photo.onerror = () => {
        photo.classList.add("hidden");
        if (thumb) {
          thumb.classList.remove("hidden");
          drawPoseSkeleton(thumb, pose);
        }
      };
    } else if (thumb) {
      photo?.classList.add("hidden");
      thumb.classList.remove("hidden");
      drawPoseSkeleton(thumb, pose);
    }
  }

  // 3. Referencia de pose: esqueleto, no la foto del maniquí (evita heredar su estilo).
  try {
    if (!hasDetection(pose)) throw new Error("la pose no tiene esqueleto detectable");
    const skeletonUrl = poseToDataUrl(pose, 512);
    attachReferenceFromUrl(skeletonUrl, `pose_${pose.id || "pose"}.png`)
      .then(() => {
        state.poseReferenceActive = true;
        if ($("strength")) $("strength").value = "0.35";
        if ($("strength-value")) $("strength-value").textContent = "0.35";
        setStatus("Pose aplicada como esqueleto de referencia (sin estilo del maniquí)");
      })
      .catch((error) => setStatus(`Pose en prompt, pero no se pudo preparar el esqueleto: ${error.message}`, true));
  } catch (error) {
    setStatus(`Pose en prompt, pero no se pudo dibujar el esqueleto: ${error.message}`, true);
  }
}

function clearImagePosePreview() {
  if (state.poseReferenceActive) {
    state.poseReferenceActive = false;
    const ref = $("ref-image");
    if (ref) ref.value = "";
    updateReferencePreview();
  }
  const badge = $("image-pose-badge");
  if (badge) badge.classList.add("hidden");
  const photo = $("image-pose-photo");
  if (photo) {
    photo.classList.add("hidden");
    photo.removeAttribute("src");
  }
  $("image-pose-thumb")?.classList.remove("hidden");
  setStatus("Miniatura de pose quitada");
}

async function uploadImageLora(file) {
  return uploadLocalLora(file, {
    scope: "image",
    family: state.family || "anima",
    input: $("lora-import-file"),
    onStatus: setStatus,
  });
}

function initImageTab() {
  on("btn-enhance", "click", enhancePrompt);
  on("btn-lora-import", "click", triggerLoraUpload);
  on("lora-import-file", "change", (event) => {
    const file = event.target?.files?.[0] || null;
    uploadImageLora(file).catch((error) => setStatus(error.message, true));
  });
  on("btn-model-card", "click", () => {
    const modelId = $("model")?.value;
    if (modelId) openModelCard(modelId).catch((error) => setStatus(error.message, true));
  });
  on("btn-generate", "click", generate);
  on("btn-cancel", "click", cancelJob);
  on("btn-new-generation", "click", () => {
    startNewGeneration().catch((error) => setStatus(error.message, true));
  });
  on("btn-save-to-oc", "click", () => {
    const item = selectedImageView();
    if (!item) {
      return;
    }
    openOcSaveModal(item).catch((error) => setStatus(error.message, true));
  });
  on("btn-negative-restore", "click", restoreNegative);
  on("btn-ref-clear", "click", clearReference);
  on("btn-image-mask-paint", "click", () => {
    if (!refObjectUrl) return;
    openMaskPainter({
      imageUrl: refObjectUrl,
      existingMaskUrl: currentImageMaskB64,
      onApply: (maskDataUrl) => {
        setImageMask(maskDataUrl);
        setStatus("Máscara de inpaint aplicada");
      },
    });
  });
  on("btn-image-mask-clear", "click", () => {
    setImageMask(null);
    setStatus("Máscara quitada");
  });
  on("size", "change", applySizeSelection);
  on("preprompt", "change", () => {
    refreshNegative().catch((error) => setStatus(error.message, true));
  });
  on("negative", "input", () => {
    state.negativeTouched = true;
  });
  on("ref-image", "change", updateReferencePreview);
  on("model", "change", (event) => {
    const carriedPrompt = currentPromptInputText();
    applyModel(event.target.value)
      .then(() => {
        if (carriedPrompt && $("prompt-general")) {
          $("prompt-general").value = carriedPrompt;
          updateGenerateButtonState();
          setStatus("Prompt conservado al cambiar de modelo");
        }
      })
      .catch((error) => setStatus(error.message, true));
  });
  on("strength", "input", (event) => {
    $("strength-value").textContent = Number(event.target.value).toFixed(2);
  });
  const orient = $("image-res-orientation");
  const qual = $("image-res-quality");
  if (orient && qual) {
    imageResolutionKit = new ResolutionKit({
      orientationSelect: orient,
      qualitySelect: qual,
      widthInput: $("width"),
      heightInput: $("height"),
      badgeEl: $("image-res-badge"),
      onChange: ({ width, height }) => {
        const match = (state.formats || []).find((f) => f.width === width && f.height === height);
        const sizeSelect = $("size");
        if (sizeSelect) {
          sizeSelect.value = match ? match.id : "manual";
        }
      },
    });
  }

  window.addEventListener("waifu:models-refresh", () => {
    refreshModelsCatalog().catch((err) => console.warn("models refresh:", err));
  });
  window.addEventListener("waifu:queue-updated", () => {
    updateGenerateState();
  });
  on("btn-reload", "click", () => {
    refreshModelsCatalog().catch((err) => console.warn("models reload:", err));
    loadLoras({ preserveSelection: true }).catch((err) =>
      console.warn("loras reload:", err)
    );
  });
}

export {
  loadParams,
  loadFormats,
  applySizeSelection,
  setSizeFromDefaults,
  refreshModelsCatalog,
  loadModels,
  loadPrepromptOptions,
  applyModel,
  applyStartupDefaults,
  readBaseParams,
  validSize,
  readSizePayload,
  refreshNegative,
  restoreNegative,
  refreshLlmStatus,
  enhancePrompt,
  startNewGeneration,
  generate,
  setProgress,
  applySavedReference,
  reuseGeneration,
  updateReferencePreview,
  clearReference,
  applyPoseToImageTab,
  clearImagePosePreview,
  getModelBadgeLabel,
  updateModelBadge,
  uploadImageLora,
  initImageTab,
};
