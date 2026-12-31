// Model Hub UI estilo LM Studio: HuggingFace + Civitai + semaforo de hardware + descarga 1-clic (T30-05).

import { translateText } from "../i18n-core.js";
import { $, on } from "../dom.js";
import { openCloudModal } from "./cloud_gpu.js";

let activeHubTab = "featured";
let activeInstalledCategory = "all";
let jobsTimer = null;
const lastJobStates = new Map();

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fitBadge(fit) {
  const lvl = fit?.level || "unknown";
  const lbl = fit?.label || "Sin datos";
  const cloudBtn = fit?.recommend_cloud
    ? ` <button type="button" class="hub-open-cloud-btn">Usar GPU Nube</button>`
    : "";
  return `<span class="hub-fit fit-${esc(lvl)}">${esc(lbl)}</span>${cloudBtn}`;
}

function formatBytesPair(done, total) {
  if (total >= 1024 ** 3) {
    return `${(done / 1024 ** 3).toFixed(2)} / ${(total / 1024 ** 3).toFixed(2)} GB`;
  }
  if (total >= 1024 ** 2) {
    return `${(done / 1024 ** 2).toFixed(1)} / ${(total / 1024 ** 2).toFixed(1)} MB`;
  }
  return `${Math.round(done / 1024)} / ${Math.round(total / 1024)} KB`;
}

function renderJobs(jobs) {
  const el = $("hub-jobs");
  if (!el) return;
  if (!jobs || !jobs.length) {
    el.innerHTML = "";
    return;
  }
  el.innerHTML = jobs
    .slice(-3)
    .reverse()
    .map((j) => {
      let state = "";
      let fillClass = "is-downloading";
      let pct = Number(j.percent || 0);
      if (j.status === "done") {
        state = `Listo (${j.files_done}/${j.files_total})`;
        fillClass = "is-done";
        pct = 100;
      } else if (j.status === "error") {
        state = `Error: ${j.error}`;
        fillClass = "is-error";
      } else if (Number(j.bytes_total) > 0) {
        pct = Math.min(100, Math.max(0, pct));
        state = `Descargando ${j.current_file || "..."} · ${pct}% (${formatBytesPair(Number(j.bytes_done || 0), Number(j.bytes_total))})`;
        fillClass = "is-downloading";
      } else {
        pct = 35;
        state = `Descargando ${j.current_file || "..."} (${j.files_done}/${j.files_total}) -> ${String(j.target || "local").toUpperCase()}`;
        fillClass = "is-downloading is-indeterminate";
      }
      return `
        <div class="hub-job-row">
          <div><strong>${esc(j.label)}</strong> · ${esc(state)}</div>
          <div class="hub-progress-track">
            <div class="hub-progress-fill ${fillClass}" style="width: ${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

const dismissedJobIds = new Set();
const pendingDismissIds = new Set();
let lastRenderedJobs = [];

async function pollJobs() {
  try {
    const res = await fetch("/api/hub/jobs", { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json();
    const jobs = data.jobs || [];
    lastRenderedJobs = jobs;
    let newlyDone = false;
    for (const j of jobs) {
      const prev = lastJobStates.get(j.id);
      if (prev !== "done" && j.status === "done") {
        if (prev) newlyDone = true;
        if (!dismissedJobIds.has(j.id) && !pendingDismissIds.has(j.id)) {
          pendingDismissIds.add(j.id);
          setTimeout(() => {
            pendingDismissIds.delete(j.id);
            dismissedJobIds.add(j.id);
            renderJobs(lastRenderedJobs.filter((x) => !dismissedJobIds.has(x.id)));
          }, 4000);
        }
      }
      lastJobStates.set(j.id, j.status);
    }
    renderJobs(jobs.filter((j) => !dismissedJobIds.has(j.id)));
    if (newlyDone) {
      fetch("/api/models?scan=1", { cache: "no-store" }).catch(() => {});
      if (activeHubTab === "civitai" || activeHubTab === "huggingface") {
        const q = $("hub-search-input")?.value?.trim() || "";
        if (q) await runSearch();
      } else {
        await selectHubTab(activeHubTab);
      }
    }
    const active = jobs.some((j) => j.status === "downloading");
    if (!active && jobsTimer) {
      clearInterval(jobsTimer);
      jobsTimer = null;
    }
  } catch {
    // ignore transient poll errors
  }
}

function startJobsPoll() {
  if (jobsTimer) return;
  jobsTimer = setInterval(pollJobs, 1500);
}

async function triggerInstall(payload) {
  try {
    const res = await fetch("/api/hub/install", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      renderJobs([{ label: payload.label || "Error", status: "error", error: data.error || "Fallo al iniciar descarga" }]);
      return;
    }
    await pollJobs();
    startJobsPoll();
  } catch (err) {
    renderJobs([{ label: payload.label || "Error", status: "error", error: err?.message || "Error de red al iniciar descarga" }]);
  }
}

function getInstallTarget() {
  if (activeHubTab === "llm") {
    return $("hub-llm-target")?.value === "gcp" ? "gcp" : "local";
  }
  return $("hub-install-target")?.value || "auto";
}

function familyCode(item) {
  const raw = String(item?.family || item?.base_model || item?.category || "").toLowerCase();
  const nameRaw = String(item?.name || item?.filename || "").toLowerCase();
  if (raw === "llm" || raw.includes("gguf")) return "LLM";
  if (raw === "editor") return "EDITOR";
  if (raw === "dependencias" || raw === "dependency" || raw === "deps") return "DEPS";
  if (raw.includes("anima") || nameRaw.includes("anima")) return "ANIMA";
  if (raw.includes("h3") || raw.includes("minimax")) return "H3";
  if (raw.includes("wan") || raw === "video") return "WAN";
  if (raw.includes("upscal")) return "UPSCALER";
  if (raw.includes("illustrious") || raw.includes("pony") || raw.includes("noob") || raw.includes("sdxl") || raw === "imagen") return "SDXL";
  return raw ? raw.toUpperCase().slice(0, 8) : "SDXL";
}

function renderCover(item, pillLabel, modelUrl) {
  const code = familyCode(item);
  const media = item?.thumbnail
    ? `<img src="${esc(item.thumbnail)}" alt="${esc(item.name || "")}" loading="lazy">`
    : `<div class="hub-card-cover-badge"><span>${esc(code)}</span></div>`;
  const mediaHtml = modelUrl
    ? `<a class="hub-card-cover-link" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer" title="Abrir ficha del modelo">${media}</a>`
    : media;
  return `
    <div class="hub-card-cover">
      ${mediaHtml}
      <span class="hub-family-pill hub-cover-family">${esc(pillLabel)}</span>
      <span class="hub-size-pill">${esc(item.size_gb)} GB</span>
    </div>
  `;
}

function bindCardEvents(container) {
  container.querySelectorAll(".hub-open-cloud-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("model-hub-modal")?.classList.add("hidden");
      openCloudModal("gcp");
    });
  });
  container.querySelectorAll(".hub-install-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      btn.disabled = true;
      try {
        const packId = btn.dataset.packId;
        const target = getInstallTarget();
        if (packId) {
          await triggerInstall({ pack_id: packId, target });
        } else {
          await triggerInstall({
            label: btn.dataset.label || "Modelo",
            target,
            files: [{
              filename: btn.dataset.filename,
              subdir: btn.dataset.subdir || "checkpoints",
              url: btn.dataset.url,
            }],
          });
        }
      } finally {
        btn.disabled = false;
      }
    });
  });
  container.querySelectorAll(".hub-use-llm-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const llmId = btn.dataset.llmId;
      if (!llmId || btn.disabled) return;
      btn.disabled = true;
      try {
        const res = await fetch("/api/hub/llm_env", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ llm_active_model: llmId }),
        });
        if (res.ok) {
          await loadLlms();
        } else {
          btn.disabled = false;
        }
      } catch {
        btn.disabled = false;
      }
    });
  });
  container.querySelectorAll(".hub-delete-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      const name = btn.dataset.name || "este modelo";
      if (!window.confirm(translateText(`¿Borrar los archivos locales de ${name}?`))) return;
      btn.disabled = true;
      try {
        const packId = btn.dataset.packId;
        const body = packId
          ? { pack_id: packId }
          : { files: [{ subdir: btn.dataset.subdir || "checkpoints", filename: btn.dataset.filename }] };
        const res = await fetch("/api/hub/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (res.ok) {
          await selectHubTab(activeHubTab);
        } else {
          const data = await res.json().catch(() => ({}));
          renderJobs([{ label: name, status: "error", error: data.error || "No se pudo borrar el modelo" }]);
        }
      } catch (err) {
        renderJobs([{ label: name, status: "error", error: err?.message || "Error de red al borrar modelo" }]);
      } finally {
        btn.disabled = false;
      }
    });
  });
}

async function loadFeatured() {
  const box = $("hub-results");
  if (!box) return;
  box.innerHTML = `<p class="hint">Cargando packs destacados...</p>`;
  let data = {};
  try {
    const res = await fetch("/api/hub/featured");
    data = await res.json().catch(() => ({}));
    if (!res.ok) {
      box.innerHTML = `<p class="hint error">${esc(data.error || "Error cargando packs destacados")}</p>`;
      return;
    }
  } catch {
    box.innerHTML = `<p class="hint error">Error de conexión cargando packs destacados.</p>`;
    return;
  }
  if ($("hub-hw-badge")) {
    $("hub-hw-badge").textContent = data.vram_gb ? `${data.gpu_name} · ${data.vram_gb} GB VRAM` : "Sin GPU activa";
  }
  const target = getInstallTarget();
  box.innerHTML = (data.packs || [])
    .map((p) => {
      const code = familyCode(p);
      const modelUrl = p.repo ? `https://huggingface.co/${p.repo}` : "";
      const titleHtml = modelUrl
        ? `<a class="hub-card-title" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer" title="Abrir en HuggingFace">${esc(p.name)}</a>`
        : `<span class="hub-card-title">${esc(p.name)}</span>`;
      const viewBtn = modelUrl
        ? `<a class="topbar-btn hub-view-link" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer">Ver ↗</a>`
        : "";
      const installedBadge = p.installed ? `<span class="hub-installed-badge">✓ Instalado</span>` : "";
      const mainBtn = p.installed
        ? `<button type="button" class="hub-delete-btn danger" data-pack-id="${esc(p.id)}" data-name="${esc(p.name)}">Borrar</button>`
        : `<button type="button" class="hub-install-btn primary" data-pack-id="${esc(p.id)}" data-target="${esc(target)}">Instalar</button>`;
      return `
        <div class="hub-card">
          ${renderCover(p, code, modelUrl)}
          <div class="hub-card-body">
            ${titleHtml}
            <div class="hub-card-meta">${esc(p.repo || p.source || "huggingface")}</div>
            <p class="hint hub-card-desc">${esc(p.description)}</p>
            <div class="hub-card-foot">
              ${fitBadge(p.fit)}
              ${installedBadge}
            </div>
          </div>
          <div class="hub-card-actions">
            ${mainBtn}
            ${viewBtn}
          </div>
        </div>
      `;
    })
    .join("");
  bindCardEvents(box);
}

async function loadLlms() {
  const box = $("hub-results");
  if (!box) return;
  box.innerHTML = `<p class="hint">Cargando asistentes LLM recomendados...</p>`;
  let data = {};
  try {
    const res = await fetch("/api/hub/llms");
    data = await res.json().catch(() => ({}));
    if (!res.ok) {
      box.innerHTML = `<p class="hint error">${esc(data.error || "Error cargando asistentes LLM")}</p>`;
      return;
    }
  } catch {
    box.innerHTML = `<p class="hint error">Error de conexión cargando asistentes LLM.</p>`;
    return;
  }
  const llmTarget = data.llm_target || "local";
  if ($("hub-llm-target")) $("hub-llm-target").value = llmTarget;
  if ($("hub-llm-ext-url")) {
    $("hub-llm-ext-url").value = data.llm_external_url || "";
    $("hub-llm-ext-url").classList.toggle("hidden", llmTarget !== "external");
  }
  if ($("hub-hw-badge")) {
    $("hub-hw-badge").textContent = data.env_label || (data.ram_gb ? `CPU Local (${data.ram_gb} GB RAM)` : "CPU Local");
  }
  const target = llmTarget === "gcp" ? "gcp" : "local";
  box.innerHTML = (data.llms || [])
    .map((p) => {
      const modelUrl = p.repo ? `https://huggingface.co/${p.repo}` : "";
      const titleHtml = modelUrl
        ? `<a class="hub-card-title" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer" title="Abrir en HuggingFace">${esc(p.name)}</a>`
        : `<span class="hub-card-title">${esc(p.name)}</span>`;
      const viewBtn = modelUrl
        ? `<a class="topbar-btn hub-view-link" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer">Ver ↗</a>`
        : "";
      let actionHtml = "";
      if (p.installed) {
        const useBtn = p.active
          ? `<button type="button" class="hub-llm-active-btn is-active" disabled>✓ Activo</button>`
          : `<button type="button" class="hub-use-llm-btn primary" data-llm-id="${esc(p.id)}">Usar</button>`;
        const delBtn = `<button type="button" class="hub-delete-btn danger" data-pack-id="${esc(p.id)}" data-name="${esc(p.name)}">Borrar</button>`;
        actionHtml = `${useBtn}${delBtn}`;
      } else {
        actionHtml = `<button type="button" class="hub-install-btn primary" data-pack-id="${esc(p.id)}" data-target="${esc(target)}">Instalar</button>`;
      }
      return `
        <div class="hub-card">
          ${renderCover(p, "LLM", modelUrl)}
          <div class="hub-card-body">
            ${titleHtml}
            <div class="hub-card-meta">${esc(p.role || p.repo || "GGUF")}</div>
            <p class="hint hub-card-desc">${esc(p.description)}</p>
            <div class="hub-card-foot">
              ${fitBadge(p.fit)}
            </div>
          </div>
          <div class="hub-card-actions">
            ${actionHtml}
            ${viewBtn}
          </div>
        </div>
      `;
    })
    .join("");
  bindCardEvents(box);
}

async function loadInstalled(category = activeInstalledCategory) {
  activeInstalledCategory = category || "all";
  const box = $("hub-results");
  const filtersEl = $("hub-installed-filters");
  if (!box) return;
  box.innerHTML = `<p class="hint">Escaneando modelos instalados...</p>`;
  let data = {};
  try {
    const res = await fetch("/api/hub/installed", { cache: "no-store" });
    data = await res.json().catch(() => ({}));
    if (!res.ok) {
      box.innerHTML = `<p class="hint error">${esc(data.error || "Error listando modelos")}</p>`;
      return;
    }
  } catch {
    box.innerHTML = `<p class="hint error">Error de conexión listando modelos.</p>`;
    return;
  }
  const counts = data.counts || {};
  const total = Number(data.total || 0);
  if ($("hub-hw-badge")) {
    $("hub-hw-badge").textContent = `${total} modelo${total === 1 ? "" : "s"} instalado${total === 1 ? "" : "s"}`;
  }
  if (filtersEl) {
    const otrosCount = (counts.otros || 0) + (counts.upscale || 0);
    const defs = [
      ["all", `Todos (${total})`],
      ["imagen", `Imagen (${counts.imagen || 0})`],
      ["editor", `Editores (${counts.editor || 0})`],
      ["video", `Vídeo (${counts.video || 0})`],
      ["llm", `LLM (${counts.llm || 0})`],
      ["dependencias", `Dependencias (${counts.dependencias || 0})`],
      ["otros", `Otros (${otrosCount})`],
    ];
    filtersEl.innerHTML = defs
      .map(([key, lbl]) => `<button type="button" class="hub-filter-pill${activeInstalledCategory === key ? " active" : ""}" data-cat="${esc(key)}">${esc(lbl)}</button>`)
      .join("");
    filtersEl.querySelectorAll(".hub-filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => loadInstalled(btn.dataset.cat || "all"));
    });
  }
  const allItems = data.items || [];
  const items = activeInstalledCategory === "all"
    ? allItems
    : allItems.filter((it) => activeInstalledCategory === "otros"
        ? (it.category === "otros" || it.category === "upscale")
        : it.category === activeInstalledCategory);
  if (!items.length) {
    box.innerHTML = `<p class="hint">No hay modelos instalados en esta categoría.</p>`;
    return;
  }
  box.innerHTML = items
    .map((it) => {
      const catLabel = it.category === "dependencias" ? "DEPS" : String(it.category || "otros").toUpperCase();
      const locLabel = it.location === "shared" ? "Biblioteca compartida" : "Local";
      const locClass = it.location === "shared" ? "is-shared" : "is-local";
      const missingDeps = Array.isArray(it.missing_deps) ? it.missing_deps : [];
      const depsBtn = missingDeps.length
        ? `<button type="button" class="hub-install-deps-btn primary" data-label="${esc(`Dependencias de ${it.filename}`)}" data-files="${esc(JSON.stringify(missingDeps))}" title="${esc(`Faltan: ${missingDeps.map((d) => d.filename).join(", ")}`)}">! Instalar dependencias</button>`
        : "";
      const delBtn = it.deletable
        ? `<button type="button" class="hub-delete-btn danger" data-filename="${esc(it.filename)}" data-subdir="${esc(it.subdir || "")}" data-name="${esc(it.filename)}">Borrar</button>`
        : "";
      return `
        <div class="hub-card">
          ${renderCover({ ...it, name: it.filename }, catLabel, "")}
          <div class="hub-card-body">
            <span class="hub-card-title" title="${esc(it.filename)}">${esc(it.filename)}</span>
            <div class="hub-card-meta">${esc(it.subdir || "models")}</div>
            <div class="hub-card-foot">
              <span class="hub-location-badge ${locClass}">${esc(locLabel)}</span>
            </div>
          </div>
          <div class="hub-card-actions">${depsBtn}${delBtn}</div>
        </div>
      `;
    })
    .join("");
  bindCardEvents(box);
  box.querySelectorAll(".hub-install-deps-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      btn.disabled = true;
      try {
        const files = JSON.parse(btn.dataset.files || "[]");
        if (files.length) {
          await triggerInstall({
            files,
            label: btn.dataset.label || "Dependencias",
            target: getInstallTarget(),
          });
        }
      } catch {} finally {
        btn.disabled = false;
      }
    });
  });
}

async function runSearch() {
  const box = $("hub-results");
  if (!box) return;
  const q = $("hub-search-input")?.value?.trim() || "";
  if (activeHubTab === "llm" && !q) {
    return loadLlms();
  }
  const type = $("hub-search-type")?.value || "Checkpoint";
  const category = $("hub-hf-category")?.value || "all";
  box.innerHTML = `<p class="hint">Buscando en ${esc(activeHubTab === "llm" ? "HuggingFace GGUF" : activeHubTab)}...</p>`;
  const url = `/api/hub/search?source=${encodeURIComponent(activeHubTab)}&q=${encodeURIComponent(q)}&type=${encodeURIComponent(type)}&category=${encodeURIComponent(category)}`;
  let data = {};
  try {
    const res = await fetch(url);
    data = await res.json().catch(() => ({}));
    if (!res.ok) {
      box.innerHTML = `<p class="hint error">${esc(data.error || "Error consultando API")}</p>`;
      return;
    }
  } catch {
    box.innerHTML = `<p class="hint error">Error de conexión consultando API.</p>`;
    return;
  }
  if ($("hub-hw-badge")) {
    $("hub-hw-badge").textContent = activeHubTab === "llm"
      ? (data.gpu_name || "CPU Local")
      : (data.vram_gb ? `${data.gpu_name} · ${data.vram_gb} GB VRAM` : "Sin GPU activa");
  }
  const items = data.items || [];
  if (!items.length) {
    box.innerHTML = `<p class="hint">Sin resultados para esa busqueda.</p>`;
    return;
  }
  const target = getInstallTarget();
  box.innerHTML = items
    .map((it) => {
      const canInstall = Boolean(it.download_url && it.filename);
      const code = familyCode(it);
      const pillLabel = it.base_model || code;
      const modelUrl = it.url || "";
      const titleHtml = modelUrl
        ? `<a class="hub-card-title" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer" title="Abrir en ${esc(it.source)}">${esc(it.name)}</a>`
        : `<span class="hub-card-title">${esc(it.name)}</span>`;
      const metaBase = `${Number(it.downloads || 0).toLocaleString()} dl${it.author ? ` · ${it.author}` : ""}`;
      const metaText = it.role ? `${it.role} · ${metaBase}` : metaBase;
      const triggers = it.triggers?.length
        ? `<p class="hint hub-card-desc">Triggers: ${esc(it.triggers.slice(0, 4).join(", "))}</p>`
        : "";
      const viewBtn = modelUrl
        ? `<a class="topbar-btn hub-view-link${canInstall ? "" : " is-full"}" href="${esc(modelUrl)}" target="_blank" rel="noopener noreferrer">${canInstall ? "Ver ↗" : `Ver en ${esc(it.source)} ↗`}</a>`
        : "";
      const installedBadge = it.installed ? `<span class="hub-installed-badge">✓ Instalado</span>` : "";
      let installBtn = "";
      if (canInstall) {
        installBtn = it.installed
          ? `<button type="button" class="hub-delete-btn danger" data-filename="${esc(it.filename)}" data-subdir="${esc(it.subdir || "checkpoints")}" data-name="${esc(it.name)}">Borrar</button>`
          : `<button type="button" class="hub-install-btn primary" data-label="${esc(it.name)}" data-filename="${esc(it.filename)}" data-subdir="${esc(it.subdir || "checkpoints")}" data-url="${esc(it.download_url)}" data-target="${esc(target)}">Instalar</button>`;
      }
      return `
        <div class="hub-card">
          ${renderCover(it, pillLabel, modelUrl)}
          <div class="hub-card-body">
            ${titleHtml}
            <div class="hub-card-meta">${esc(metaText)}</div>
            ${triggers}
            <div class="hub-card-foot">
              ${fitBadge(it.fit)}
              ${installedBadge}
            </div>
          </div>
          <div class="hub-card-actions">${installBtn}${viewBtn}</div>
        </div>
      `;
    })
    .join("");
  bindCardEvents(box);
}

async function loadTokensStatus() {
  try {
    const res = await fetch("/api/hub/config");
    if (!res.ok) return;
    const data = await res.json().catch(() => ({}));
    if ($("hub-tokens-status")) {
      $("hub-tokens-status").textContent = `HF: ${data.has_hf_token ? "guardado" : "vacio"} · Civitai: ${data.has_civitai_key ? "guardado" : "vacio"}`;
    }
  } catch {
    // ignore transient status errors
  }
}

function selectHubTab(tab) {
  activeHubTab = tab;
  document.querySelectorAll(".hub-tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.hubTab === tab);
  });
  const isSearch = tab === "civitai" || tab === "huggingface" || tab === "llm";
  $("hub-llm-env-bar")?.classList.toggle("hidden", tab !== "llm");
  $("hub-installed-filters")?.classList.toggle("hidden", tab !== "installed");
  document.querySelector(".hub-target-wrap")?.classList.toggle("hidden", tab === "llm" || tab === "tokens" || tab === "installed");
  $("hub-search-bar")?.classList.toggle("hidden", !isSearch);
  $("hub-search-type")?.classList.toggle("hidden", tab !== "civitai");
  $("hub-hf-category")?.classList.toggle("hidden", tab !== "huggingface");
  const searchInput = $("hub-search-input");
  if (searchInput) {
    searchInput.placeholder = tab === "llm"
      ? "Buscar cualquier LLM GGUF en HuggingFace (ej. qwen 14b gguf)..."
      : "Buscar modelo o LoRA (ej. anime, sdxl, minimax, wan)...";
  }
  $("hub-tokens-pane")?.classList.toggle("hidden", tab !== "tokens");
  $("hub-results")?.classList.toggle("hidden", tab === "tokens");
  if (tab === "featured") loadFeatured();
  else if (tab === "tokens") loadTokensStatus();
  else if (tab === "installed") loadInstalled();
  else if (tab === "llm") (searchInput?.value?.trim() ? runSearch() : loadLlms());
  else runSearch();
}

export function initModelHub() {
  const modal = $("model-hub-modal");
  if (!modal) return;

  on("btn-model-hub", "click", () => {
    modal.classList.remove("hidden");
    selectHubTab(activeHubTab);
    pollJobs();
  });

  on("btn-model-hub-close", "click", () => modal.classList.add("hidden"));
  modal.addEventListener("click", (e) => {
    if (e.target === modal) modal.classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      modal.classList.add("hidden");
    }
  });

  document.querySelectorAll(".hub-tab-btn").forEach((b) => {
    b.addEventListener("click", () => selectHubTab(b.dataset.hubTab || "featured"));
  });

  on("btn-hub-search", "click", runSearch);
  $("hub-search-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") runSearch();
  });
  $("hub-hf-category")?.addEventListener("change", () => {
    if (activeHubTab === "huggingface") runSearch();
  });

  $("hub-llm-target")?.addEventListener("change", (e) => {
    $("hub-llm-ext-url")?.classList.toggle("hidden", e.target.value !== "external");
    if ($("hub-llm-env-status")) $("hub-llm-env-status").textContent = "";
  });

  on("btn-hub-llm-env-save", "click", async () => {
    const btn = $("btn-hub-llm-env-save");
    const llm_target = $("hub-llm-target")?.value || "local";
    const llm_external_url = $("hub-llm-ext-url")?.value?.trim() || "";
    const statusEl = $("hub-llm-env-status");
    if (btn) btn.disabled = true;
    try {
      const res = await fetch("/api/hub/llm_env", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm_target, llm_external_url }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (statusEl) statusEl.textContent = data.error || "Error guardando entorno";
        return;
      }
      if (statusEl) statusEl.textContent = "Entorno LLM guardado";
      await loadLlms();
    } catch {
      if (statusEl) statusEl.textContent = "Error de conexión guardando entorno";
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  on("btn-hub-save-tokens", "click", async () => {
    const btn = $("btn-hub-save-tokens");
    const hf_token = $("hub-hf-token")?.value?.trim();
    const civitai_api_key = $("hub-civitai-key")?.value?.trim();
    const body = {};
    if (hf_token) body.hf_token = hf_token;
    if (civitai_api_key) body.civitai_api_key = civitai_api_key;
    if (btn) btn.disabled = true;
    try {
      const res = await fetch("/api/hub/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (res.ok) {
        if ($("hub-hf-token")) $("hub-hf-token").value = "";
        if ($("hub-civitai-key")) $("hub-civitai-key").value = "";
        await loadTokensStatus();
      } else if ($("hub-tokens-status")) {
        const data = await res.json().catch(() => ({}));
        $("hub-tokens-status").textContent = data.error || "Error guardando tokens";
      }
    } catch {
      if ($("hub-tokens-status")) $("hub-tokens-status").textContent = "Error de conexión guardando tokens";
    } finally {
      if (btn) btn.disabled = false;
    }
  });
}
