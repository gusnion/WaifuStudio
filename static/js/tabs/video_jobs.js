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

function updateRow(row, job, busy) {
  const { status, gen_id } = job;
  const p = job.progress || {};
  const active = job.is_active ?? status === "running";
  const percent = p.percent == null ? null : Math.max(0, Math.min(100, Math.round(p.percent)));
  const detail = [];
  if (status === "paused") detail.push(tr(active ? "GPU reservada" : "En espera"));
  if (active) {
    if (p.step != null && p.total) detail.push(tr(`paso ${p.step}/${p.total}`));
    if (p.block != null && p.blocks) detail.push(`${tr("Bloque")} ${p.block}/${p.blocks}`);
    if (percent != null) detail.push(`${percent}%`);
    if (!detail.length && status === "running") detail.push(tr("Preparando vídeo…"));
    if (p.node != null) detail.push(`${tr("Nodo")} ${p.node}`);
  }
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
  const rows = new Map();
  const kinds = new Map();
  const busy = new Set();
  const cancelled = new Set();
  const visible = () => $("panel-video").classList.contains("active") && !document.hidden;
  let timer, revision = 0, jobs = [], actionError = "";

  // Compatibilidad con el servidor anterior, que solo enumera IDs y estados.
  async function readJob(job) {
    const { job_id: id, gen_id: gen } = job;
    if (!id || gen == null || cancelled.has(id)) return null;
    let kind = job.kind || kinds.get(gen);
    let item = state.videoViewer.items.find(item => item.id === gen);
    if (!kind) {
      if (!item?.kind) item = await api(`/api/gallery/${encodeURIComponent(gen)}`, { timeoutMs });
      kind = item.kind;
      kinds.set(gen, kind);
    }
    if (!job.kind && item?.status === "cancelled") cancelled.add(id);
    if (cancelled.has(id)) return null;
    if (kind !== "video") return null;
    if (job.progress || job.status !== "running") return job;
    const detail = await api(jobPath(id), { timeoutMs });
    return detail.status === "running" ? { ...job, progress: detail.progress } : null;
  }

  function render(message = actionError) {
    error.textContent = message;
    error.hidden = !message;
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
    busy.add(id);
    actionError = "";
    render();
    try {
      const result = await api(`${jobPath(id)}/${action}`, { method: "POST", timeoutMs });
      // El servidor anterior conserva los cancelados en /api/jobs hasta su turno.
      if (result?.status === "cancelled") cancelled.add(id);
    } catch (err) {
      actionError = `#${jobs.find(job => job.job_id === id)?.gen_id ?? "?"} · ${err.message}`;
    } finally {
      busy.delete(id);
      await refresh();
    }
  }

  async function refresh() {
    clearTimeout(timer);
    const request = ++revision;
    if (!visible()) return;
    let retry = false;
    try {
      const { items } = await api("/api/jobs", { timeoutMs });
      if (request !== revision || !visible()) return;
      const results = await Promise.allSettled(items.map(readJob));
      if (request !== revision || !visible()) return;
      retry = results.some(result => result.status === "rejected" && result.reason?.status !== 404);
      jobs = results.map(result => result.value).filter(Boolean);
      jobs.sort((a, b) => Number(b.is_active ?? b.status === "running") - Number(a.is_active ?? a.status === "running"));
      render(retry ? tr("No se pudo actualizar la cola") : actionError);
      onChange(jobs);
    } catch (err) {
      if (request !== revision || !visible()) return;
      retry = true;
      render(`${tr("No se pudo actualizar la cola")} · ${err.message}`);
    } finally {
      if (request === revision && visible() && (jobs.length || retry)) {
        timer = setTimeout(refresh, 2000);
      }
    }
  }

  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("waifu:language-changed", () => render());
  return refresh;
}
