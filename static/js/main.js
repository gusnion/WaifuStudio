// WaifuStudio — Punto de Entrada y Orquestación Principal
// Qué hace: arranque initApp, atajos globales, REQUIRED_IDS y registro de pestañas.
// Qué no hace: no implementa lógica de generación ni manejo interno de pestañas.
// Dependencias: static/js/state.js, static/js/dom.js, tabs/* y components/*.

import { state, PANEL_SECTIONS } from "./state.js";
import { $, on, setStatus, setVideoStatus, setEditorStatus, setUpscaleStatus, showUiBanner, initSeedRandom, toggleSeedRandom, panelSectionKey, readStoredSection, storeSection, initPanelSections } from "./dom.js";
import { initCompare, setImageCompareEnabled, setEditorCompareEnabled, imageCompareActive, editorCompareActive, editorCompareSelecting } from "./components/compare.js";
import { initLightbox, closeLightbox } from "./components/lightbox.js";
import { initPromptZones, renderZoneEditor } from "./components/prompt_zones.js";
import { initPromptPopover, closeZoneInsert } from "./components/prompt_popover.js";
import { initOcPicker, openOcModal, loadCharacters, loadOcCatalog, loadOcPreprompts, closeOcConfirmModal, closeOcSaveModal } from "./components/oc_picker.js";
import { initOcTrain, closeTrainModal } from "./components/oc_train.js";
import { initLoras, closeLoraLibrary, closeLoraModal } from "./components/loras.js";
import { initVision, closeVisionModal } from "./components/vision.js";
import { initPreprompts, closePrepromptModal } from "./components/preprompts.js";
import { initImageTab, loadParams, loadFormats, loadModels, refreshNegative, applyStartupDefaults, refreshLlmStatus } from "./tabs/image.js";
import { initImageViewer, loadImageViewer } from "./tabs/image_viewer.js";
import { initVideoTab, applyVideoEngine, loadVideoViewer } from "./tabs/video.js";
import { initVideoH3, loadH3Profiles } from "./tabs/video_h3.js";
import { initEditorTab, updateEditorControls, updateEditorMode, loadEditorStatus, loadEditorGallery } from "./tabs/editor.js";
import { initUpscalerTab, applyUpscaleKind, loadUpscaleGallery, loadUpscaleModels, upscaleCompareActive, setUpscaleCompareActive } from "./tabs/upscaler.js";
import { initGalleryTab, loadGalleryTab, closeGalleryModal, closeCustomTagsModal } from "./tabs/gallery.js";
import { initHeader } from "./components/header.js";
import { initCloudGpu } from "./components/cloud_gpu.js";
import { initCloudWizard } from "./components/cloud_wizard.js";
import { initModelHub } from "./components/model_hub.js";
import { initFirstRun } from "./components/first_run.js";
import { initMaskPainter } from "./components/mask_painter.js";
import { initOnboardingTour } from "./components/onboarding_tour.js";
import { initPackPresets } from "./components/pack_presets.js";
import { initTheme } from "./components/theme.js";
import { initTooltipHelp } from "./components/tooltip_help.js";
import { initTimelineTab, refreshTimelineMedia } from "./tabs/timeline.js";
import { initAudioTab, loadAudioClips } from "./tabs/audio.js";
import { initAddons, loadAddons } from "./tabs/addons.js";
import { initModelDefaults } from "./components/model_defaults.js";
import { initEditorMultiview } from "./components/editor_multiview.js";
import { initGuideTab } from "./tabs/guide.js";
import { initI18n } from "./i18n.js";

let previousTabBeforeSocial = "image";

function switchTab(tab) {
  if (tab !== "social") {
    previousTabBeforeSocial = tab;
  }
  const image = tab === "image";
  const editor = tab === "editor";
  const video = tab === "video";
  const audio = tab === "audio";
  const timeline = tab === "timeline";
  const upscaler = tab === "upscaler";
  const gallery = tab === "gallery";
  const oc = tab === "oc";
  const social = tab === "social";
  const guide = tab === "guide";
  const addons = tab === "addons";

  $("tab-image").classList.toggle("active", image);
  $("tab-editor").classList.toggle("active", editor);
  $("tab-video").classList.toggle("active", video);
  const tabAudioEl = $("tab-audio");
  if (tabAudioEl) tabAudioEl.classList.toggle("active", audio);
  const tabTimelineEl = $("tab-timeline");
  if (tabTimelineEl) tabTimelineEl.classList.toggle("active", timeline);
  $("tab-upscaler").classList.toggle("active", upscaler);
  $("tab-gallery").classList.toggle("active", gallery);
  const tabOcEl = $("tab-oc");
  if (tabOcEl) tabOcEl.classList.toggle("active", oc);
  const btnSocialEl = $("btn-social");
  if (btnSocialEl) btnSocialEl.classList.toggle("active", social);
  const tabGuideEl = $("tab-guide");
  if (tabGuideEl) tabGuideEl.classList.toggle("active", guide);
  const tabAddonsEl = $("tab-addons");
  if (tabAddonsEl) tabAddonsEl.classList.toggle("active", addons);

  $("panel-image").classList.toggle("active", image);
  $("panel-editor").classList.toggle("active", editor);
  $("panel-video").classList.toggle("active", video);
  const panelAudioEl = $("panel-audio");
  if (panelAudioEl) {
    panelAudioEl.classList.toggle("active", audio);
    panelAudioEl.hidden = !audio;
  }
  const panelTimelineEl = $("panel-timeline");
  if (panelTimelineEl) {
    panelTimelineEl.classList.toggle("active", timeline);
    panelTimelineEl.hidden = !timeline;
  }
  $("panel-upscaler").classList.toggle("active", upscaler);
  $("panel-gallery").classList.toggle("active", gallery);
  const panelOcEl = $("panel-oc");
  if (panelOcEl) {
    panelOcEl.classList.toggle("active", oc);
    panelOcEl.hidden = !oc;
    if (oc) {
      openOcModal();
    }
  }
  const panelSocialEl = $("panel-social");
  if (panelSocialEl) {
    panelSocialEl.classList.toggle("active", social);
    panelSocialEl.hidden = !social;
  }
  const panelGuideEl = $("panel-guide");
  if (panelGuideEl) {
    panelGuideEl.classList.toggle("active", guide);
    panelGuideEl.hidden = !guide;
  }
  const panelAddonsEl = $("panel-addons");
  if (panelAddonsEl) {
    panelAddonsEl.classList.toggle("active", addons);
    panelAddonsEl.hidden = !addons;
  }
  if (timeline) {
    refreshTimelineMedia();
  }
  if (audio) {
    loadAudioClips().catch(() => {});
  }
  if (image) {
    loadImageViewer().catch((error) => setStatus(error.message, true));
  }
  if (video) {
    loadVideoViewer().catch((error) => setVideoStatus(error.message, true));
  }
  if (editor) {
    loadEditorGallery(state.editorGallery.page || 1).catch((error) => setEditorStatus(error.message, true));
  }
  if (upscaler) {
    applyUpscaleKind();
    loadUpscaleGallery(state.upscaleGallery.page || 1).catch((error) => setUpscaleStatus(error.message, true));
  }
  if (gallery && !state.galleryTab.items.length) {
    loadGalleryTab(1).catch((error) => setStatus(error.message, true));
  }
  if (addons) {
    loadAddons().catch((error) => setStatus(error.message, true));
  }
}

const REQUIRED_IDS = [
  "job-status", "video-status", "tab-image", "tab-video", "tab-editor", "tab-upscaler",
  "btn-enhance", "llm-status", "prompt-general", "btn-generate", "btn-cancel", "btn-seed-random",
  "btn-negative-restore", "btn-ref-clear", "btn-lightbox-close", "lightbox", "btn-new-generation", "btn-describe-image",
  "btn-describe-ref", "describe-file", "btn-download-image", "btn-save-to-oc", "image-preview", "image-preview-img",
  "image-preview-empty", "image-preview-info", "btn-image-compare", "image-compare", "image-compare-stage", "image-compare-before",
  "image-compare-after", "image-compare-handle", "image-compare-ratio", "btn-toggle-image-thumbs", "image-prev-page", "image-next-page",
  "image-page-info", "image-thumbs", "video-gallery-prev", "video-gallery-next", "btn-reload", "btn-video-reload",
  "btn-video-generate", "btn-video-cancel", "video-engine", "video-mode", "video-h3-profile", "video-h3-profile-note",
  "video-h3-seconds", "video-h3-seconds-info", "video-h3-aspect", "video-h3-size", "video-h3-size-info", "video-h3-variant",
  "video-h3-sage", "video-h3-guide", "btn-h3-insert-template", "btn-h3-copy-guide", "h3-guide-status", "video-input-hint",
  "video-h3-prompt-actions", "btn-h3-prompt", "video-h3-prompt-strength", "h3-prompt-status", "video-v2v-input", "enhance-hint",
  "video-preview", "video-preview-empty", "video-preview-info", "video-prev-page", "video-next-page", "video-page-info",
  "video-thumbs", "btn-toggle-video-thumbs", "btn-new-video", "editor-prompt", "editor-refs", "editor-refs-field",
  "editor-refs-hint", "editor-size", "editor-manual-size", "editor-negative", "editor-steps", "editor-cfg",
  "editor-recipe-mode", "editor-pose-preset", "editor-preserve-structure",
  "editor-cfg-note", "editor-result", "editor-preview", "editor-preview-img", "editor-preview-empty", "btn-editor-compare",
  "btn-toggle-editor-thumbs", "editor-compare", "editor-compare-stage", "editor-compare-before", "editor-compare-after", "editor-compare-handle",
  "editor-compare-ratio", "btn-editor-generate", "btn-editor-open-gallery", "btn-editor-edit-result", "btn-editor-download", "editor-gallery-thumbs",
  "editor-gallery-prev", "editor-gallery-next", "editor-gallery-info", "panel-upscaler", "upscale-kind", "upscale-source-field",
  "upscale-source-label", "upscale-source-info", "upscale-file-field", "upscale-file", "upscale-mode", "upscale-denoise", "upscale-passes-field", "upscale-passes",
  "upscale-sharpen-field", "upscale-sharpen", "upscale-sharpen-method", "upscale-gallery-thumbs", "upscale-gallery-prev", "upscale-gallery-next", "upscale-gallery-info",
  "upscale-model-field", "upscale-model", "upscale-model-note", "upscale-rife-model", "upscale-ckpt-field", "upscale-ckpt", "upscale-ckpt-note",
  "upscale-multiplier-field", "upscale-multiplier", "btn-upscale", "btn-upscale-cancel", "upscale-status", "upscale-progress",
  "upscale-progress-fill", "upscale-progress-text", "upscale-preview", "upscale-preview-img", "upscale-preview-video", "upscale-preview-empty",
  "btn-upscale-compare", "upscale-compare", "upscale-compare-stage", "upscale-compare-before", "upscale-compare-after", "upscale-compare-handle", "upscale-compare-ratio",
  "btn-toggle-upscale-thumbs", "tab-gallery", "panel-gallery", "gallery-filter", "gallery-tag-search", "btn-gallery-clean-failed",
  "btn-manage-custom-tags", "btn-gallery-refresh", "gallery-grid", "gallery-empty", "gallery-prev", "gallery-info",
  "gallery-next", "gallery-modal", "gallery-modal-media", "gallery-modal-info", "gallery-modal-prompt", "btn-gallery-use-ref",
  "btn-gallery-animate", "btn-gallery-edit", "btn-gallery-upscale", "btn-gallery-delete", "btn-gallery-download", "btn-gallery-close",
  "size", "preprompt", "btn-preprompt-manage", "btn-preprompt-close", "preprompt-form", "preprompt-modal",
  "negative", "zone-editor", "prompt-final", "btn-copy-prompt", "zone-insert-form", "zone-insert-cancel",
  "zone-popover-close", "zone-popover-search", "zone-popover-insert", "zone-popover-clear", "zone-ocs-extras", "zone-ocs-traits",
  "ref-image", "model", "strength", "strength-value", "btn-oc-train",
  "btn-oc-add", "oc-catalog-group", "oc-catalog-search", "oc-form", "btn-oc-new",
  "btn-oc-cancel-edit", "btn-oc-extras-move", "btn-oc-save-close", "btn-oc-save-confirm", "oc-save-modal",
  "btn-oc-train-close", "oc-train-modal", "btn-train-more", "btn-train-start", "train-rank", "train-epochs",
  "train-trigger", "train-auto-tags", "train-tag-threshold", "btn-lora-modal", "lora-modal", "btn-lora-close",
  "btn-lora-done", "btn-lora-clear", "lora-search", "btn-lora-manage", "btn-lora-manage-modal", "lora-library-modal",
  "btn-lora-library-close", "lora-library-status", "lora-library-list", "lora-library-form", "lora-library-form-title", "lora-form-id",
  "lora-form-family", "lora-form-file", "lora-form-display", "lora-form-trigger", "lora-form-weight", "lora-form-source",
  "lora-form-license", "lora-form-notes", "lora-form-description", "lora-form-image", "lora-form-url", "lora-form-triggers", "lora-form-keywords", "lora-form-recommended", "btn-lora-form-cancel", "vision-modal",
  "btn-vision-close", "vision-status", "vision-mode", "vision-empty", "vision-caption-block", "vision-caption", "btn-vision-copy-caption",
  "vision-tags-block", "vision-tags", "btn-vision-copy-tags", "btn-vision-insert-caption", "btn-vision-insert-tags",
  "btn-vision-tags-only", "btn-vision-llm", "custom-tags-modal", "custom-tags-status", "btn-custom-tags-close", "custom-tags-form", "custom-tag-name",
  "custom-tag-category", "custom-tag-count", "btn-custom-tag-add", "custom-tags-list",
];

function bind() {
  const missing = REQUIRED_IDS.filter((id) => !$(id));
  if (missing.length) {
    showUiBanner("UI desactualizada: recarga con Ctrl+F5");
    setStatus("UI desactualizada: recarga con Ctrl+F5", true);
    console.error("bind: faltan elementos de la UI", missing);
  }
  on("tab-image", "click", () => switchTab("image"));
  on("tab-editor", "click", () => { switchTab("editor"); updateEditorMode(); });
  on("tab-video", "click", () => switchTab("video"));
  const tabAudio = $("tab-audio");
  if (tabAudio) {
    on("tab-audio", "click", () => switchTab("audio"));
  }
  const tabTimeline = $("tab-timeline");
  if (tabTimeline) {
    on("tab-timeline", "click", () => switchTab("timeline"));
  }
  on("tab-upscaler", "click", () => switchTab("upscaler"));
  on("tab-gallery", "click", () => switchTab("gallery"));
  const tabOc = $("tab-oc");
  if (tabOc) {
    on("tab-oc", "click", () => switchTab("oc"));
  }
  const btnSocial = $("btn-social");
  if (btnSocial) {
    on("btn-social", "click", () => switchTab("social"));
  }
  const tabGuide = $("tab-guide");
  if (tabGuide) {
    on("tab-guide", "click", () => switchTab("guide"));
  }
  const tabAddons = $("tab-addons");
  if (tabAddons) {
    on("tab-addons", "click", () => switchTab("addons"));
  }
  on("btn-seed-random", "click", () => toggleSeedRandom());
  on("btn-video-seed-random", "click", () => toggleSeedRandom(setVideoStatus));
  on("btn-editor-seed-random", "click", () => toggleSeedRandom(setEditorStatus));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeLightbox(); closeGalleryModal(); closeCustomTagsModal();
      if (imageCompareActive) setImageCompareEnabled(false);
      if (editorCompareActive || editorCompareSelecting) setEditorCompareEnabled(false);
      if (upscaleCompareActive) setUpscaleCompareActive(false);
      closeVisionModal(); closePrepromptModal(); closeLoraLibrary(); closeLoraModal();
      closeOcConfirmModal(false); closeOcSaveModal();
      const trainModal = $("oc-train-modal");
      if (trainModal && !trainModal.classList.contains("hidden")) { closeTrainModal(); return; }
      const panelOc = $("panel-oc");
      if (panelOc && !panelOc.hidden) return;
      const panelSocial = $("panel-social");
      if (panelSocial && !panelSocial.hidden) {
        switchTab(previousTabBeforeSocial || "image");
        const btnSocial = $("btn-social");
        if (btnSocial) btnSocial.focus();
        return;
      }
    }
  });
  initHeader(); initCloudGpu(); initCloudWizard(); initModelHub(); initI18n(); initTooltipHelp(); initFirstRun(); initMaskPainter(); initOnboardingTour(); initPackPresets(); initTheme();
  initCompare(); initLightbox(); initPromptZones(); initPromptPopover();
  initOcPicker(); initOcTrain(); initLoras(); initVision(); initPreprompts();
  window.addEventListener("waifu:switch-tab", (event) => {
    const target = event.detail && event.detail.tab;
    if (target) switchTab(target);
  });
  initImageViewer(); initImageTab(); initVideoTab(); initVideoH3();
  initModelDefaults();
  initEditorTab(); initUpscalerTab(); initTimelineTab(); initGalleryTab(); initGuideTab();
  initEditorMultiview();
  initAddons();
  return missing.length === 0;
}

async function init() {
  const failures = [];
  const settle = async (label, fn) => {
    try {
      return await fn();
    } catch (error) {
      failures.push(label);
      console.error(`init: fallo en ${label}`, error);
      return undefined;
    }
  };
  try {
    const bound = await settle("bind", bind);
    if (bound === false) {
      failures.push("bind");
    }
    await settle("secciones", initPanelSections);
    await settle("seed aleatoria", initSeedRandom);
    await settle("perfiles H3", loadH3Profiles);
    await settle("video", applyVideoEngine);
    await settle("audio", initAudioTab);
    await settle("editor", () => {
      updateEditorControls();
      updateEditorMode();
    });
    await settle("parámetros", loadParams);
    await settle("formatos", loadFormats);
    await settle("modelos", loadModels);
    await settle("catálogo OC", loadOcCatalog);
    await settle("preprompts OC", loadOcPreprompts);
    await settle("OCs", loadCharacters);
    await settle("negativo", refreshNegative);
    await settle("defaults de arranque", applyStartupDefaults);
    await settle("visor de video", () => loadVideoViewer());
    await settle("visor de imagen", () => loadImageViewer());
    await settle("galería del editor", () => loadEditorGallery(1));
    await settle("upscaler", () => loadUpscaleGallery(1));
    await settle("modelos de upscaler", loadUpscaleModels);
    await settle("zonas", renderZoneEditor);
    await settle("estado del editor", loadEditorStatus);
    await settle("estado del LLM", refreshLlmStatus);
    setInterval(refreshLlmStatus, 15000);
  } catch (error) {
    console.error("init", error);
    setStatus(`Error al iniciar: ${error.message}`, true);
    return;
  }
  if (failures.length) {
    setStatus(`Fallaron: ${failures.join(", ")}`, true);
  } else {
    setStatus("Listo");
  }
}

document.addEventListener("DOMContentLoaded", init);

let resizeThumbsTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeThumbsTimer);
  resizeThumbsTimer = setTimeout(() => {
    if ($("panel-image")?.classList.contains("active")) {
      loadImageViewer().catch(() => {});
    } else if ($("panel-video")?.classList.contains("active")) {
      loadVideoViewer().catch(() => {});
    } else if ($("panel-editor")?.classList.contains("active")) {
      loadEditorGallery(state.editorGallery.page || 1).catch(() => {});
    } else if ($("panel-upscaler")?.classList.contains("active")) {
      loadUpscaleGallery(state.upscaleGallery.page || 1).catch(() => {});
    }
  }, 250);
});

export {
  switchTab,
  panelSectionKey,
  readStoredSection,
  storeSection,
  initPanelSections,
  REQUIRED_IDS,
  bind,
  init,
};
