// WaifuStudio — Selector de Presets de Packs Curados para Imagen y Vídeo

import { $, setStatus, setVideoStatus } from "../dom.js";
import { state } from "../state.js";
import { mergeZonesText, updateGenerateState } from "./prompt_zones.js";

const IMAGE_CATEGORIES = new Set(["styles", "poses", "outfits", "lighting", "camera", "mixed"]);
const VIDEO_CATEGORIES = new Set(["video_prompts", "camera", "lighting", "mixed"]);
const TAG_PROFILES = new Set(["anima", "animagine", "sdxl_tags"]);

let cachedPacks = [];

function isTagProfileActive() {
  const prof = String(state.prompt_profile || "").trim().toLowerCase();
  if (!prof) return (state.family || "anima") !== "sdxl_natural";
  return TAG_PROFILES.has(prof);
}

function appendUniqueCsv(targetEl, addition) {
  if (!targetEl || !addition) return;
  const cur = String(targetEl.value || "").trim();
  const existing = new Set(
    cur
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean)
  );
  const toAdd = String(addition)
    .split(",")
    .map((s) => s.trim())
    .filter((part) => part && !existing.has(part.toLowerCase()));
  if (!toAdd.length) return;
  targetEl.value = cur ? `${cur}, ${toAdd.join(", ")}` : toAdd.join(", ");
  targetEl.dispatchEvent(new Event("input", { bubbles: true }));
}

function appendUniqueProse(targetEl, addition) {
  if (!targetEl || !addition) return;
  const clean = String(addition).trim();
  if (!clean) return;
  const cur = String(targetEl.value || "").trim();
  if (cur.toLowerCase().includes(clean.toLowerCase())) return;
  targetEl.value = cur ? `${cur}, ${clean}` : clean;
  targetEl.dispatchEvent(new Event("input", { bubbles: true }));
}

async function applyImagePackItem(item) {
  const tagMode = isTagProfileActive();
  const text = tagMode
    ? (item.keywords || item.preprompt || item.prompt || item.description || "")
    : (item.description || item.prompt || item.keywords || item.preprompt || "");

  if (text) {
    if (tagMode) {
      try {
        await mergeZonesText(text);
        updateGenerateState();
      } catch {
        appendUniqueCsv($("prompt-general"), text);
      }
    } else {
      appendUniqueProse($("prompt-general"), text);
    }
  }

  if (item.negative) {
    const negEl = $("negative");
    if (negEl) {
      appendUniqueCsv(negEl, item.negative);
      state.negativeTouched = true;
    }
  }

  if (typeof item.strength === "number" && $("strength")) {
    $("strength").value = String(item.strength);
    $("strength").dispatchEvent(new Event("input", { bubbles: true }));
  }

  setStatus(`Preset aplicado: ${item.label || item.name}`);
}

function applyVideoPackItem(item) {
  const text = item.description || item.prompt || item.keywords || item.preprompt || "";
  if (text) {
    appendUniqueProse($("video-prompt"), text);
  }
  if (item.motion_focus) {
    const focusSel = $("video-prompt-focus");
    if (focusSel) {
      const targetVal = String(item.motion_focus).trim().toLowerCase();
      const hasOpt = Array.from(focusSel.options).some((o) => o.value.toLowerCase() === targetVal);
      if (hasOpt) {
        focusSel.value = targetVal;
        focusSel.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
  }
  if (item.negative && $("video-negative")) {
    appendUniqueCsv($("video-negative"), item.negative);
  }
  setVideoStatus(`Preset de vídeo aplicado: ${item.label || item.name}`);
}

function collectItemsForContext(packs, context) {
  const allowed = context === "video" ? VIDEO_CATEGORIES : IMAGE_CATEGORIES;
  const result = [];
  for (const pack of packs || []) {
    const packType = String(pack.type || "mixed").toLowerCase();
    for (const item of pack.items || []) {
      const cat = String(item.category || packType || "mixed").toLowerCase();
      if (context === "image" && cat === "video_prompts") continue;
      if (context === "video" && !allowed.has(cat) && packType !== "video_prompts") continue;
      if (context === "image" && !allowed.has(cat) && packType === "video_prompts") continue;
      result.push({
        packId: pack.id,
        packName: pack.name || pack.id,
        item,
      });
    }
  }
  return result;
}

function renderDrawer(context, bodyId, countId) {
  const body = $(bodyId);
  const countEl = $(countId);
  if (!body) return;

  const entries = collectItemsForContext(cachedPacks, context);
  if (countEl) {
    countEl.textContent = entries.length ? `(${entries.length})` : "";
  }

  body.replaceChildren();
  if (!entries.length) {
    const empty = document.createElement("div");
    empty.className = "pack-presets-empty";
    const span = document.createElement("span");
    span.className = "field-hint";
    span.textContent = context === "video"
      ? "Sin packs de vídeo instalados."
      : "Sin packs de estilos/poses instalados.";
    const linkBtn = document.createElement("button");
    linkBtn.type = "button";
    linkBtn.className = "pack-presets-link";
    linkBtn.textContent = "Importar en Packs & Addons →";
    linkBtn.addEventListener("click", () => {
      $("tab-addons")?.click();
    });
    empty.append(span, linkBtn);
    body.appendChild(empty);
    return;
  }

  // Agrupar por pack para mantener el drawer ordenado
  const byPack = new Map();
  for (const entry of entries) {
    if (!byPack.has(entry.packId)) {
      byPack.set(entry.packId, { name: entry.packName, items: [] });
    }
    byPack.get(entry.packId).items.push(entry.item);
  }

  for (const [, group] of byPack) {
    const grp = document.createElement("div");
    grp.className = "pack-presets-group";

    const hdr = document.createElement("div");
    hdr.className = "pack-presets-group-title";
    hdr.textContent = group.name;
    grp.appendChild(hdr);

    const chips = document.createElement("div");
    chips.className = "pack-presets-chips";
    for (const item of group.items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pack-preset-chip";
      btn.textContent = item.label || item.name || "Preset";
      const preview = item.notes || item.description || item.keywords || item.prompt || item.preprompt || "";
      if (preview) btn.title = preview;
      btn.addEventListener("click", () => {
        if (context === "video") applyVideoPackItem(item);
        else applyImagePackItem(item);
      });
      chips.appendChild(btn);
    }
    grp.appendChild(chips);
    body.appendChild(grp);
  }
}

export async function refreshPackPresets() {
  try {
    const res = await fetch("/api/packs", { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json().catch(() => ({}));
    cachedPacks = Array.isArray(data.packs) ? data.packs : [];
  } catch {
    cachedPacks = [];
  }
  renderDrawer("image", "image-packs-body", "image-packs-count");
  renderDrawer("video", "video-packs-body", "video-packs-count");
}

export function initPackPresets() {
  if (document.body.dataset.packPresetsBound === "1") return;
  document.body.dataset.packPresetsBound = "1";
  window.addEventListener("waifu:packs-changed", () => {
    refreshPackPresets();
  });
  refreshPackPresets();
}
