// WaifuStudio — Pestaña de Galería Principal
// Qué hace: visualización de creaciones, filtros por modelo, búsqueda por tags y borrado.
// Qué no hace: no genera nuevos medios ni entrena modelos LoRA.
// Dependencias: static/js/state.js, static/js/dom.js y static/js/api.js.

import { translateText } from "../i18n-core.js";
import { state, GALLERY_PAGE_SIZE } from "../state.js";
import {
  $,
  on,
  setStatus,
  setVideoStatus,
  formatGalleryDate,
  isVideoUrl,
  downloadUrlFor,
} from "../dom.js";
import { api, postJson } from "../api.js";
import { createGalleryReader, isGalleryPending } from "./gallery_refresh.js";
import { renderGenerationProgress } from "./video_jobs.js";
import { openLightbox } from "../components/lightbox.js";
import { switchTab } from "../navigation.js";
import {
  setUpscaleStatus,
  clearUpscaleSelection,
  applyUpscaleKind,
  loadUpscaleGallery,
  selectUpscaleSource,
} from "./upscaler.js";
import {
  setEditorStatus,
  setEditorEditSource,
  updateEditorMode,
  updateEditorControls,
} from "./editor.js";
import { attachReferenceFromUrl } from "../components/prompt_popover.js";
import {
  attachVideoFrameFromUrl,
  attachFileInputFromUrl,
  applyVideoEngine,
  clearVideoRefs,
} from "./video.js";
import { reuseGeneration } from "./image.js";

let galleryModalItem = null;
let galleryModalProgress = null;
const pendingCards = new Map();
const readGalleryPage = createGalleryReader(
  "panel-gallery",
  () => loadGalleryTab(state.galleryTab.page, { background: true }),
  updateGalleryProgress
);

function galleryJob(item) {
  return item.live_job || { gen_id: item.id, status: item.status };
}

function updateGalleryProgress(items) {
  for (const item of items) {
    const card = pendingCards.get(item.id);
    if (card) {
      // El clic de la tarjeta abre el visor con la última lectura.
      card.item.live_job = item.live_job;
      renderGenerationProgress(card.host, galleryJob(item));
    }
    if (galleryModalProgress && galleryModalItem.id === item.id) {
      if (card) renderGenerationProgress(galleryModalProgress, galleryJob(item));
      else openGalleryModal(item);
    }
  }
}

function galleryKindLabel(kind) {
  if (kind === "image") {
    return "Imagen";
  }
  if (kind === "video") {
    return "Vídeo";
  }
  if (kind === "audio") {
    return "Audio";
  }
  return kind || "Sin tipo";
}

function galleryStatusLabel(status) {
  if (status === "queued") {
    return "En cola";
  }
  if (status === "running") {
    return "Generando";
  }
  if (status === "error") {
    return "No se pudo generar";
  }
  if (status === "cancelled") {
    return "cancelado";
  }
  return status || "sin estado";
}

function galleryItemUrl(item) {
  const urls = (item && item.urls) || [];
  return urls.length ? urls[0] : null;
}

function galleryPromptPreview(prompt, max = 90) {
  const text = String(prompt || "").trim();
  return text.length > max ? `${text.slice(0, max)}…` : text;
}


function renderGalleryTab() {
  const grid = $("gallery-grid");
  const empty = $("gallery-empty");
  const gallery = state.galleryTab;
  pendingCards.clear();
  grid.replaceChildren();
  grid.scrollTop = 0;
  if (!gallery.items.length) {
    empty.textContent =
      gallery.kind === "video"
        ? "Sin vídeos."
        : gallery.kind === "image"
        ? "Sin imágenes."
        : gallery.kind === "audio"
        ? "Sin audios."
        : "Sin generaciones.";
    empty.classList.remove("hidden");
    grid.classList.add("hidden");
  } else {
    empty.classList.add("hidden");
    grid.classList.remove("hidden");
  }
  for (const item of gallery.items) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "gallery-card";
    const title = item.prompt ? `#${item.id} ${item.prompt}` : `Generación #${item.id}`;
    card.title = title;
    card.setAttribute("aria-label", title);
    const media = document.createElement("span");
    media.className = "gallery-card-media";
    const url = galleryItemUrl(item);
    const isAudio = Boolean(
      (item.kind === "audio" || /\.(wav|mp3)(?:[?#]|$)/i.test(url || "")) && url
    );
    if (isAudio) {
      media.classList.add("is-audio");
      media.appendChild(createAudioPlayer(url, true));
    } else if (url && isVideoUrl(url)) {
      const video = document.createElement("video");
      video.src = url;
      video.muted = true;
      video.preload = "metadata";
      video.playsInline = true;
      video.addEventListener("loadedmetadata", () => {
        if (Number.isFinite(video.duration) && video.duration > 0.15) {
          video.currentTime = 0.15;
        }
      });
      media.appendChild(video);
    } else if (url) {
      const img = document.createElement("img");
      img.src = url;
      img.alt = item.prompt || `Generación #${item.id}`;
      img.loading = "lazy";
      img.addEventListener("error", () => {
        const ph = document.createElement("span");
        ph.className = "thumb-missing";
        ph.textContent = "Miniatura no disponible";
        img.replaceWith(ph);
      });
      media.appendChild(img);
    } else if (isGalleryPending(item)) {
      const placeholder = document.createElement("span");
      placeholder.className = "gallery-pending-placeholder";
      pendingCards.set(item.id, { host: placeholder, item });
      media.appendChild(placeholder);
    } else {
      const missing = document.createElement("span");
      missing.className = "thumb-missing";
      missing.textContent = item.status === "error" ? "No se pudo generar" : "Sin resultado";
      media.appendChild(missing);
    }
    const badge = document.createElement("span");
    badge.className = "gallery-badge";
    badge.textContent = galleryKindLabel(item.kind);
    media.appendChild(badge);
    card.appendChild(media);
    const preview = galleryPromptPreview(item.prompt);
    if (preview) {
      const text = document.createElement("span");
      text.className = "gallery-card-prompt";
      text.textContent = preview;
      card.appendChild(text);
    }
    if (item.status !== "done" && !pendingCards.has(item.id)) {
      const status = document.createElement("span");
      status.className = "gallery-card-status";
      if (item.status === "error" || item.status === "cancelled") {
        status.classList.add("error");
      }
      status.textContent = galleryStatusLabel(item.status);
      card.appendChild(status);
    }
    card.addEventListener("click", () => openGalleryModal(item));
    grid.appendChild(card);
  }
  updateGalleryProgress(gallery.items);
  $("gallery-info").textContent = `página ${gallery.page} de ${gallery.total}`;
  $("gallery-prev").disabled = gallery.page <= 1;
  $("gallery-next").disabled = gallery.page >= gallery.total;
}

async function loadGalleryTab(page = 1, { background = false } = {}) {
  const gallery = state.galleryTab;
  const wanted = Math.max(1, Math.trunc(Number(page)) || 1);
  const offset = (wanted - 1) * GALLERY_PAGE_SIZE;
  const kind = gallery.kind ? `&kind=${encodeURIComponent(gallery.kind)}` : "";
  const qParam = gallery.q ? `&q=${encodeURIComponent(gallery.q)}` : "";
  const data = await readGalleryPage(
    `/api/gallery?limit=${GALLERY_PAGE_SIZE}&offset=${offset}${kind}${qParam}`,
    background
  );
  if (!data) return;
  const items = data.items || [];
  const count = Number(data.count);
  const total = Number.isFinite(count) && count > 0 ? count : items.length;
  gallery.total = Math.max(1, Math.ceil(total / GALLERY_PAGE_SIZE));
  if (wanted > gallery.total && gallery.total > 0) {
    return await loadGalleryTab(gallery.total);
  }
  gallery.page = wanted;
  gallery.items = items;
  const scrollTop = $("gallery-grid").scrollTop;
  renderGalleryTab();
  if (background) $("gallery-grid").scrollTop = scrollTop;
}

function createAudioPlayer(url, compact = false) {
  const wrap = document.createElement("div");
  wrap.className = compact ? "audio-player audio-player-compact" : "audio-player";
  wrap.addEventListener("click", (event) => event.stopPropagation());
  const audio = new Audio(url);
  audio.preload = "metadata";
  const play = document.createElement("button");
  play.type = "button";
  play.className = "audio-play";
  play.setAttribute("aria-label", "Reproducir audio");
  play.textContent = "▶";
  const bar = document.createElement("input");
  bar.type = "range";
  bar.min = "0";
  bar.max = "1000";
  bar.value = "0";
  bar.className = "audio-progress";
  bar.setAttribute("aria-label", "Progreso del audio");
  const time = document.createElement("span");
  time.className = "audio-time";
  time.textContent = "0:00";
  const volume = document.createElement("input");
  volume.type = "range";
  volume.min = "0";
  volume.max = "1";
  volume.step = "0.05";
  volume.value = "1";
  volume.className = "audio-volume";
  volume.setAttribute("aria-label", "Volumen");
  const fmt = (value) => {
    const seconds = Number.isFinite(value) ? Math.max(0, Math.floor(value)) : 0;
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  };
  play.addEventListener("click", () => {
    if (audio.paused) audio.play().catch(() => {});
    else audio.pause();
  });
  audio.addEventListener("play", () => { play.textContent = "❚❚"; });
  audio.addEventListener("pause", () => { play.textContent = "▶"; });
  audio.addEventListener("timeupdate", () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      bar.value = String(Math.round((audio.currentTime / audio.duration) * 1000));
    }
    time.textContent = `${fmt(audio.currentTime)} / ${fmt(audio.duration)}`;
  });
  bar.addEventListener("input", () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      audio.currentTime = (Number(bar.value) / 1000) * audio.duration;
    }
  });
  volume.addEventListener("input", () => { audio.volume = Number(volume.value); });
  wrap.append(play, bar, time, volume);
  return wrap;
}

function openGalleryModal(item) {
  const modal = $("gallery-modal");
  const media = $("gallery-modal-media");
  if (!modal || !item) {
    return;
  }
  closeGalleryModal();
  galleryModalItem = item;
  const url = galleryItemUrl(item);
  if (url && item.kind === "audio") {
    media.appendChild(createAudioPlayer(url, false));
  } else if (url && isVideoUrl(url)) {
    const video = document.createElement("video");
    video.src = url;
    video.controls = true;
    video.autoplay = true;
    video.playsInline = true;
    media.appendChild(video);
  } else if (url) {
    const img = document.createElement("img");
    img.src = url;
    img.alt = item.prompt || `Generación #${item.id}`;
    media.appendChild(img);
  } else if (isGalleryPending(item)) {
    galleryModalProgress = document.createElement("span");
    galleryModalProgress.className = "gallery-pending-placeholder";
    renderGenerationProgress(galleryModalProgress, galleryJob(item));
    media.appendChild(galleryModalProgress);
  } else {
    const missing = document.createElement("p");
    missing.className = "empty";
    missing.textContent =
      item.status === "error" ? "Sin resultado (error)" : "Sin resultado";
    media.appendChild(missing);
  }
  $("gallery-modal-info").textContent = `#${item.id} · ${galleryKindLabel(
    item.kind
  )} · ${formatGalleryDate(item.created_at)}`;
  const prompt = $("gallery-modal-prompt");
  prompt.textContent = item.prompt || "Sin prompt.";
  prompt.classList.toggle("hidden", !item.prompt);
  $("btn-gallery-download").disabled = !downloadUrlFor(url);
  const isImage = item.kind === "image";
  const isVideo = item.kind === "video";
  const hasUrl = Boolean(url);
  $("btn-gallery-use-ref").disabled = !(isImage && hasUrl);
  $("btn-gallery-animate").disabled = !(isImage && hasUrl);
  $("btn-gallery-edit").disabled = !(isImage && hasUrl);
  $("btn-gallery-upscale").disabled = !((isImage || isVideo) && hasUrl);
  modal.classList.remove("hidden");
}

function closeGalleryModal() {
  const modal = $("gallery-modal");
  if (!modal) {
    return;
  }
  const media = $("gallery-modal-media");
  if (media) {
    for (const video of media.querySelectorAll("video")) {
      video.pause();
    }
    media.replaceChildren();
  }
  galleryModalItem = null;
  galleryModalProgress = null;
  modal.classList.add("hidden");
}

async function deleteGalleryItem() {
  if (!galleryModalItem) return;
  const id = galleryModalItem.id;
  if (!confirm(translateText(`¿Eliminar la generación #${id} y sus archivos del disco?`))) return;
  try {
    await api(`/api/gallery/${id}`, { method: "DELETE" });
    closeGalleryModal();
    setStatus(`Generación #${id} eliminada.`);
    await loadGalleryTab(state.galleryTab.page);
  } catch (err) {
    setStatus(`Error al borrar: ${err.message}`, true);
  }
}

async function cleanFailedGenerations() {
  if (!confirm(translateText("¿Eliminar todas las generaciones fallidas de la base de datos?"))) return;
  try {
    const res = await api("/api/gallery/clean_failed", { method: "POST" });
    setStatus(`Limpieza completada: ${res.cleaned} generaciones eliminadas.`);
    await loadGalleryTab(1);
  } catch (err) {
    setStatus(`Error en limpieza: ${err.message}`, true);
  }
}


async function openCustomTagsModal() {
  const modal = $("custom-tags-modal");
  if (!modal) return;
  $("custom-tags-status").textContent = "Cargando...";
  modal.classList.remove("hidden");
  await refreshCustomTagsList();
}

function closeCustomTagsModal() {
  const modal = $("custom-tags-modal");
  if (!modal) return;
  modal.classList.add("hidden");
}

async function refreshCustomTagsList() {
  const container = $("custom-tags-list");
  if (!container) return;
  try {
    const data = await api("/api/tags/custom");
    const tags = Array.isArray(data) ? data : (data.tags || []);
    container.replaceChildren();
    if (!tags.length) {
      const p = document.createElement("p");
      p.className = "empty";
      p.textContent = "No hay tags personalizadas en data/registry/tags_danbooru.json.";
      container.appendChild(p);
    } else {
      for (const t of tags) {
        const item = document.createElement("div");
        item.className = "custom-tag-item";
        const info = document.createElement("div");
        info.className = "custom-tag-item-info";
        const nameSpan = document.createElement("strong");
        nameSpan.textContent = t.name;
        const catSpan = document.createElement("span");
        catSpan.className = "custom-tag-item-cat";
        catSpan.textContent = t.category || "general";
        const countSpan = document.createElement("span");
        countSpan.className = "custom-tag-item-count";
        countSpan.textContent = `(${t.count || 0} posts)`;
        info.appendChild(nameSpan);
        info.appendChild(catSpan);
        info.appendChild(countSpan);

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "custom-tag-item-del";
        delBtn.textContent = "Eliminar";
        delBtn.title = `Eliminar ${t.name}`;
        delBtn.addEventListener("click", async () => {
          if (!confirm(translateText(`¿Eliminar tag personalizada "${t.name}"?`))) return;
          try {
            await api(`/api/tags/custom/${encodeURIComponent(t.name)}`, { method: "DELETE" });
            $("custom-tags-status").textContent = `Tag "${t.name}" eliminada`;
            await refreshCustomTagsList();
          } catch (err) {
            $("custom-tags-status").textContent = `Error: ${err.message}`;
          }
        });

        item.appendChild(info);
        item.appendChild(delBtn);
        container.appendChild(item);
      }
    }
    $("custom-tags-status").textContent = `${tags.length} tags personalizadas`;
  } catch (err) {
    $("custom-tags-status").textContent = `Error: ${err.message}`;
  }
}

async function submitCustomTag(event) {
  event.preventDefault();
  const nameInput = $("custom-tag-name");
  const catInput = $("custom-tag-category");
  const countInput = $("custom-tag-count");
  const name = nameInput.value.trim();
  if (!name) return;
  const category = catInput.value;
  const count = parseInt(countInput.value, 10) || 100;
  try {
    await postJson("/api/tags/custom", { name, category, count });
    nameInput.value = "";
    $("custom-tags-status").textContent = `Tag "${name}" guardada`;
    await refreshCustomTagsList();
  } catch (err) {
    $("custom-tags-status").textContent = `Error: ${err.message}`;
  }
}

function downloadGalleryItem() {
  const downloadUrl = downloadUrlFor(galleryItemUrl(galleryModalItem));
  if (!downloadUrl) {
    return;
  }
  window.location.href = downloadUrl;
}

async function useGalleryItemAsReference(item) {
  closeGalleryModal();
  switchTab("image");
  await reuseGeneration(item);
  const name =
    ((item.outputs || [])[0]) || "galeria-" + item.id + ".png";
  await attachReferenceFromUrl(galleryItemUrl(item), name);
  setStatus(`#${item.id} cargada como referencia`);
}

async function animateGalleryItem(item) {
  closeGalleryModal();
  switchTab("video");
  if ($("video-mode")) {
    $("video-mode").value = "i2v";
  }
  if ($("video-last-image")) {
    $("video-last-image").value = "";
  }
  const v2vInput = $("video-v2v-input");
  if (v2vInput) {
    v2vInput.value = "";
  }
  const v2vWrap = $("video-v2v-preview-wrap");
  if (v2vWrap) {
    v2vWrap.classList.add("hidden");
  }
  const v2vPreview = $("video-v2v-preview");
  if (v2vPreview) {
    v2vPreview.src = "";
  }
  clearVideoRefs();
  applyVideoEngine();
  const name =
    ((item.outputs || [])[0]) || "galeria-" + item.id + ".png";
  await attachFileInputFromUrl("video-image", galleryItemUrl(item), name);
  setVideoStatus(`#${item.id} como primer fotograma`);
}

async function editGalleryItemInEditor(item) {
  closeGalleryModal();
  switchTab("editor");
  $("editor-mode").value = "edit";
  await setEditorEditSource(galleryItemUrl(item), null);
  updateEditorMode({ sync: false });
  $("editor-prompt").focus();
}

async function upscaleGalleryItem(item) {
  closeGalleryModal();
  $("upscale-kind").value = item.kind === "video" ? "video" : "image";
  clearUpscaleSelection();
  switchTab("upscaler");
  applyUpscaleKind();
  await loadUpscaleGallery(1);
  if (!state.upscaleSources.some((entry) => entry.id === item.id)) {
    state.upscaleSources.push(item);
  }
  selectUpscaleSource(item.id);
  setUpscaleStatus(`#${item.id} seleccionada como origen`);
}


function initGalleryTab() {
  on("gallery-filter", "change", () => {
    state.galleryTab.kind = $("gallery-filter").value;
    loadGalleryTab(1).catch((error) => setStatus(error.message, true));
  });
  on("gallery-tag-search", "input", (e) => {
    state.galleryTab.q = e.target.value.trim();
    loadGalleryTab(1).catch((error) => setStatus(error.message, true));
  });
  on("btn-gallery-clean-failed", "click", () => {
    cleanFailedGenerations().catch((error) => setStatus(error.message, true));
  });
  on("btn-manage-custom-tags", "click", openCustomTagsModal);
  on("btn-custom-tags-close", "click", closeCustomTagsModal);
  on("custom-tags-form", "submit", submitCustomTag);
  on("custom-tags-modal", "click", (event) => {
    if (event.target === $("custom-tags-modal")) {
      closeCustomTagsModal();
    }
  });
  on("gallery-prev", "click", () => {
    loadGalleryTab(state.galleryTab.page - 1).catch((error) =>
      setStatus(error.message, true)
    );
  });
  on("gallery-next", "click", () => {
    loadGalleryTab(state.galleryTab.page + 1).catch((error) =>
      setStatus(error.message, true)
    );
  });
  on("btn-gallery-refresh", "click", () => {
    loadGalleryTab(state.galleryTab.page).catch((error) =>
      setStatus(error.message, true)
    );
  });
  on("btn-gallery-close", "click", closeGalleryModal);
  on("btn-gallery-delete", "click", deleteGalleryItem);
  on("btn-gallery-download", "click", downloadGalleryItem);
  on("btn-gallery-use-ref", "click", () => {
    if (!galleryModalItem) {
      return;
    }
    useGalleryItemAsReference(galleryModalItem).catch((error) =>
      setStatus(error.message, true)
    );
  });
  on("btn-gallery-animate", "click", () => {
    if (!galleryModalItem) {
      return;
    }
    animateGalleryItem(galleryModalItem).catch((error) =>
      setVideoStatus(error.message, true)
    );
  });
  on("btn-gallery-edit", "click", () => {
    if (!galleryModalItem) {
      return;
    }
    editGalleryItemInEditor(galleryModalItem).catch((error) =>
      setEditorStatus(error.message, true)
    );
  });
  on("btn-gallery-upscale", "click", () => {
    if (!galleryModalItem) {
      return;
    }
    upscaleGalleryItem(galleryModalItem).catch((error) =>
      setUpscaleStatus(error.message, true)
    );
  });
  on("gallery-modal", "click", (event) => {
    if (event.target === $("gallery-modal")) {
      closeGalleryModal();
    }
  });
  on("gallery-modal-media", "click", (event) => {
    const target = event.target;
    if (target && target.tagName === "IMG" && target.getAttribute("src")) {
      openLightbox(target.getAttribute("src"), target.alt || "Galería");
    }
  });
  window.addEventListener("waifu:language-changed", () => updateGalleryProgress(state.galleryTab.items));
  window.addEventListener("waifu:queue-updated", (event) => {
    if (event.detail?.status && $("panel-gallery")?.classList.contains("active")) {
      loadGalleryTab(state.galleryTab.page, { background: true }).catch(() => {});
    }
  });
}

export {
  galleryKindLabel,
  galleryStatusLabel,
  galleryItemUrl,
  galleryPromptPreview,
  renderGalleryTab,
  loadGalleryTab,
  openGalleryModal,
  closeGalleryModal,
  deleteGalleryItem,
  cleanFailedGenerations,
  openCustomTagsModal,
  closeCustomTagsModal,
  refreshCustomTagsList,
  submitCustomTag,
  downloadGalleryItem,
  useGalleryItemAsReference,
  animateGalleryItem,
  editGalleryItemInEditor,
  upscaleGalleryItem,
  initGalleryTab,
};
