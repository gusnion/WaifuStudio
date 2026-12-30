// La cola del servidor incluye trabajos de otras ventanas y de Timeline.
import { api } from "../api.js";
import { $ } from "../dom.js";
import { translateText as tr } from "../i18n-core.js";
import { state } from "../state.js";

const timeoutMs = 15000;
const jobPath = id => `/api/jobs/${encodeURIComponent(id)}`;

export function videoJobLabel(status) {
  return tr({
    queued: "En cola", running: "Generando", pausing: "Pausando...",
    paused: "En pausa", cancelled: "Cancelado",
  }[status] || "Sin resultado");
}

function generationTime(job, compact = false) {
  const value = job.elapsed_seconds;
  if (!Number.isFinite(value) || value < 0) return "";
  const seconds = Math.floor(value);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return compact ? clock : `${tr("Tiempo de generación")} ${clock}`;
}

function progressPercent(p) {
  const value = p.percent ?? (p.step != null && p.total > 0 ? 100 * p.step / p.total : null);
  return Number.isFinite(value) ? Math.max(0, Math.min(100, Math.round(value))) : null;
}

// Conservar los nodos entre sondeos para no reiniciar la barra ni perder el foco.
export function renderGenerationProgress(host, job, compact = false) {
  if (host.children.length !== 4) {
    host.replaceChildren();
    for (const tag of ["strong", "progress", "span", "span"]) {
      host.appendChild(document.createElement(tag));
    }
  }
  host.classList.add("generation-progress");
  host.classList.toggle("is-compact", compact);
  const [label, bar, detail, time] = host.children;
  const { status, gen_id } = job;
  const p = job.progress || {};
  const active = job.is_active ?? (status === "running" || status === "pausing");
  const percent = active ? progressPercent(p) : 0;
  const title = `#${gen_id} · ${videoJobLabel(status)}`;
  if (label.textContent !== title) label.textContent = title;
  bar.max = 100;
  bar.setAttribute("aria-label", title);
  if (percent == null && status !== "paused") bar.removeAttribute("value");
  else bar.value = percent ?? 0;
  const parts = [], blocks = [];
  if (active) {
    if (p.step != null && p.total) parts.push(tr(`paso ${p.step}/${p.total}`));
    if (percent != null) parts.push(`${percent}%`);
    if (!compact && p.passes > 0) blocks.push(`${tr("Pasada")} ${p.passes}`);
    if ((!compact || !parts.length) && p.block != null && p.blocks) {
      blocks.push(`${tr("Bloque")} ${p.block}/${p.blocks}`);
    }
  }
  detail.textContent = [parts.join(" · "), blocks.join(" · ")].filter(Boolean).join("\n");
  detail.hidden = !detail.textContent;
  time.textContent = active ? generationTime(job, compact) : "";
  time.hidden = !time.textContent;
}

function updateRow(row, job, busy) {
  const { status, gen_id } = job;
  const p = job.progress || {};
  const active = job.is_active ?? status === "running";
  const percent = progressPercent(p);
  const detail = [];
  if (status === "paused") detail.push(tr(active ? "GPU reservada" : "En espera"));
  if (active) {
    if (p.step != null && p.total) detail.push(tr(`paso ${p.step}/${p.total}`));
    else if (job.steps && p.step == null && !percent) detail.push(`${tr("Pasos recibidos")} 0/${job.steps}`);
    if (p.passes > 0) detail.push(`${tr("Pasada")} ${p.passes}`);
    if (p.block != null && p.blocks) detail.push(`${tr("Bloque")} ${p.block}/${p.blocks}`);
    if (percent != null) detail.push(`${percent}%`);
    if (!detail.length && status === "running") detail.push(tr("Preparando vídeo…"));
    if (p.node != null) detail.push(`${tr("Nodo")} ${p.node}`);
  }
  const elapsed = active && generationTime(job);
  if (elapsed) detail.push(elapsed);
  row.item.dataset.status = status;
  const title = `#${gen_id} · ${videoJobLabel(status)}`;
  if (row.title.textContent !== title) row.title.textContent = title;
  row.detail.textContent = detail.join(" · ");
  row.detail.hidden = !detail.length;
  row.bar.hidden = !active || (status === "paused" && percent == null);
  row.bar.setAttribute("aria-label", tr(`Generación #${gen_id}`));
  if (percent == null) row.bar.removeAttribute("value");
  else row.bar.value = percent;
  for (const [button, action, label, allowed] of [
    [row.toggle, ...(job.can_resume ? ["resume", "Reanudar", true] : ["pause", "Pausar", job.can_pause])],
    [row.cancel, "cancel", "Cancelar", job.can_cancel !== false],
  ]) {
    button.hidden = !allowed;
    button.disabled = busy;
    button.dataset.action = action;
    button.textContent = tr(label);
    button.setAttribute("aria-label", `${tr(label)} #${gen_id}`);
  }
}

function createRow(id, act) {
  const item = document.createElement("li");
  const info = document.createElement("div");
  const title = document.createElement("strong");
  const detail = document.createElement("small");
  const bar = document.createElement("progress");
  bar.max = 100;
  title.setAttribute("role", "status");
  info.append(title, detail);
  const toggle = document.createElement("button");
  const cancel = document.createElement("button");
  for (const button of [toggle, cancel]) {
    button.type = "button";
    button.addEventListener("click", () => act(id, button.dataset.action));
  }
  item.append(info, toggle, cancel, bar);
  return { item, title, detail, bar, toggle, cancel };
}

export function initVideoJobs(onChange) {
  const panel = $("video-jobs");
  if (!panel) return;
  const list = $("video-jobs-list");
  const error = $("video-jobs-error");
  const checked = $("video-jobs-checked");
  const rows = new Map();
  const metadata = new Map();
  const busy = new Set();
  const cancelled = new Set();
  const visible = () => $("panel-video").classList.contains("active") && !document.hidden;
  let timer, reader, lastChecked, readError, actionError;
  let jobs = [];

  // Compatibilidad con el servidor anterior, que solo enumera IDs y estados.
  async function readJob(job, signal) {
    const { job_id: id, gen_id: gen } = job;
    if (!id || gen == null || cancelled.has(id)) return null;
    let info = metadata.get(id);
    let item = state.videoViewer.items.find(item => item.id === gen);
    if (!info) {
      if (!item?.kind && !job.kind) item = await api(`/api/gallery/${encodeURIComponent(gen)}`, { timeoutMs, signal });
      if (signal.aborted) return null;
      info = { kind: job.kind || item?.kind, steps: item?.params?.steps };
      if (item || info.kind !== "video") metadata.set(id, info);
    }
    if (!job.kind && item?.status === "cancelled") cancelled.add(id);
    if (cancelled.has(id)) return null;
    if (info.kind !== "video") return null;
    job = { ...info, ...job };
    if (job.progress || job.status !== "running") return job;
    const detail = await api(jobPath(id), { timeoutMs, signal });
    return detail.status === "running" ? {
      ...job, progress: detail.progress, elapsed_seconds: detail.elapsed_seconds ?? job.elapsed_seconds,
    } : null;
  }

  function render() {
    const messages = [];
    if (actionError) messages.push(`#${actionError.gen} · ${tr(actionError.message)}`);
    if (readError) {
      messages.push(tr(readError.name === "TimeoutError"
        ? "La consulta de la cola agotó el tiempo de espera. Reintentando…"
        : "No se pudo actualizar la cola. Reintentando…"));
    }
    const message = messages.join(" · ");
    if (error.textContent !== message) error.textContent = message;
    error.hidden = !message;
    if (checked && lastChecked) checked.textContent = `${tr("Última consulta")} ${lastChecked}`;
    panel.hidden = !jobs.length && !message;
    $("video-jobs-count").textContent = String(jobs.length);
    for (const [id, row] of rows) {
      if (!jobs.some(job => job.job_id === id)) {
        row.item.remove();
        rows.delete(id);
      }
    }
    // Conservar el foco de los botones mientras cambian los pasos.
    jobs.forEach((job, index) => {
      const id = job.job_id;
      if (!rows.has(id)) rows.set(id, createRow(id, act));
      const row = rows.get(id);
      updateRow(row, job, busy.has(id));
      if (list.children[index] !== row.item) list.insertBefore(row.item, list.children[index] || null);
    });
  }

  async function act(id, action) {
    if (busy.has(id)) return;
    const gen = jobs.find(job => job.job_id === id)?.gen_id;
    busy.add(id);
    actionError = null;
    render();
    try {
      const result = await api(`${jobPath(id)}/${action}`, { method: "POST", timeoutMs });
      // El servidor anterior conserva los cancelados en /api/jobs hasta su turno.
      if (result?.status === "cancelled") {
        cancelled.add(id);
        jobs = jobs.filter(job => job.job_id !== id);
      }
    } catch (err) {
      actionError = { gen, message: err.message };
    } finally {
      busy.delete(id);
      render();
      await refresh();
    }
  }

  async function refresh() {
    clearTimeout(timer);
    // Solo se sustituyen las lecturas. Nunca abortar ni reenviar una acción.
    reader?.abort();
    if (!visible()) return;
    reader = new AbortController();
    const { signal } = reader;
    try {
      const { items } = await api("/api/jobs", { timeoutMs, signal });
      if (signal.aborted || !visible()) return;
      const results = await Promise.allSettled(items.map(job => readJob(job, signal)));
      if (signal.aborted || !visible()) return;
      const current = new Set(items.map(item => item.job_id));
      for (const id of metadata.keys()) if (!current.has(id)) metadata.delete(id);
      for (const id of cancelled) if (!current.has(id)) cancelled.delete(id);
      readError = null;
      jobs = results.map((result, index) => {
        if (result.status === "fulfilled") return result.value;
        if (result.reason?.status === 404) return null;
        readError ??= result.reason;
        return jobs.find(job => job.job_id === items[index].job_id);
      }).filter(Boolean);
      if (!readError) lastChecked = new Date().toLocaleTimeString();
      jobs.sort((a, b) => Number(b.is_active ?? b.status === "running") - Number(a.is_active ?? a.status === "running"));
      render();
      onChange(jobs);
    } catch (err) {
      if (signal.aborted || !visible()) return;
      readError = err;
      render();
    } finally {
      if (!signal.aborted && visible() && (jobs.length || readError)) {
        timer = setTimeout(refresh, 2000);
      }
    }
  }

  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("waifu:language-changed", render);
  return refresh;
}
