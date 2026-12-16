// Control UI para alternar entre GPU Local, Google Cloud (L4) y URL Remota generica (T-05).

import { $, on } from "../dom.js";

let currentStatus = null;
let selectedPane = "local";
let pollTimer = null;

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startPolling(intervalMs = 4000, maxTicks = 20) {
  stopPolling();
  let ticks = 0;
  pollTimer = setInterval(async () => {
    ticks += 1;
    const data = await refreshCloudStatus(false);
    if (data?.engine?.online) {
      setFeedback(`Conectado: ${data.engine.gpu ? `${data.engine.gpu.name} (${data.engine.gpu.vram_total_gb} GB)` : data.active_url}`);
      stopPolling();
    } else if (ticks >= maxTicks) {
      stopPolling();
    }
  }, intervalMs);
}

function setFeedback(text, isError = false) {
  const el = $("cloud-gpu-feedback");
  if (!el) return;
  el.textContent = text || "";
  el.style.color = isError ? "var(--danger, #ff6b6b)" : "";
}

function showPane(mode) {
  selectedPane = mode;
  for (const m of ["local", "gcp", "remote"]) {
    const pane = $(`cloud-pane-${m}`);
    if (pane) pane.classList.toggle("hidden", m !== mode);
  }
  document.querySelectorAll(".cloud-mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.cloudMode === mode);
  });
}

function renderStatus(data) {
  currentStatus = data;
  const dot = $("cloud-gpu-dot");
  const label = $("cloud-gpu-label");
  const summary = $("cloud-gpu-summary");
  const cfg = data?.config || {};
  const eng = data?.engine || {};
  const vm = data?.vm || {};
  const sess = data?.session || {};

  const mode = cfg.mode || "local";
  const online = Boolean(eng.online);
  const gpu = eng.gpu;
  const cleanGpuName = gpu
    ? String(gpu.name || "GPU")
        .replace(/^cuda:\d+\s*/i, "")
        .replace(/\s*:\s*cudaMallocAsync.*$/i, "")
        .replace(/NVIDIA\s+GeForce\s+/i, "")
        .replace(/NVIDIA\s+/i, "")
        .trim()
    : "";
  const gpuShort = gpu ? `${cleanGpuName} ${gpu.vram_total_gb}GB` : (online ? "Online" : "Offline");

  if (dot) {
    dot.classList.toggle("is-online", online);
    dot.classList.toggle("is-remote", Boolean(data?.is_remote));
  }
  if (label) {
    const prefix = mode === "gcp" ? "GCP" : (mode === "remote" ? "Nube" : "Local");
    label.textContent = `${prefix}: ${gpuShort}`;
  }
  if (summary) {
    const parts = [
      `Modo: ${mode.toUpperCase()}`,
      `Engine: ${online ? gpuShort : "Desconectado"}`,
      `URL: ${data?.active_url || "-"}`,
    ];
    if (mode === "gcp") {
      parts.push(`VM: ${vm.vm_state || "UNKNOWN"}`);
      if (sess.elapsed_min > 0) {
        parts.push(`Sesion: ${sess.elapsed_min} min (~$${sess.estimated_usd})`);
      }
    }
    summary.textContent = parts.join(" · ");
  }

  if ($("cloud-gcp-account")) {
    const acc = data?.gcp_account || "";
    if (acc) {
      $("cloud-gcp-account").textContent = `Cuenta GCP: ${acc}`;
    } else if (vm.vm_state && vm.vm_state !== "UNKNOWN") {
      $("cloud-gcp-account").textContent = "Cuenta GCP: no conectada (usa el boton para iniciar sesion)";
    }
  }
  if ($("cloud-gcp-project")) $("cloud-gcp-project").value = cfg.project_id || "";
  if ($("cloud-gcp-zone")) $("cloud-gcp-zone").value = cfg.zone || "us-east4-c";
  if ($("cloud-gcp-instance")) $("cloud-gcp-instance").value = cfg.instance_name || "waifu-gpu-l4";
  if ($("cloud-gcp-machine")) $("cloud-gcp-machine").value = cfg.machine_type || "g2-standard-12";
  if ($("cloud-gcp-prov")) $("cloud-gcp-prov").value = cfg.provisioning_model || "SPOT";
  if ($("cloud-gcp-idle")) $("cloud-gcp-idle").value = cfg.idle_shutdown_min || 20;
  if ($("cloud-remote-url") && cfg.remote_url) $("cloud-remote-url").value = cfg.remote_url;
}

export async function refreshCloudStatus(checkVm = false) {
  try {
    const res = await fetch(`/api/cloud/status?check_vm=${checkVm ? "1" : "0"}`);
    if (!res.ok) return null;
    const data = await res.json();
    renderStatus(data);
    return data;
  } catch {
    return null;
  }
}

export function closeCloudModal() {
  const modal = $("cloud-gpu-modal");
  if (modal) modal.classList.add("hidden");
}

function collectGcpConfig() {
  return {
    project_id: $("cloud-gcp-project")?.value?.trim(),
    zone: $("cloud-gcp-zone")?.value?.trim(),
    instance_name: $("cloud-gcp-instance")?.value?.trim(),
    machine_type: $("cloud-gcp-machine")?.value,
    provisioning_model: $("cloud-gcp-prov")?.value,
    idle_shutdown_min: Number($("cloud-gcp-idle")?.value || 20),
  };
}

export function initCloudGpu() {
  const btnOpen = $("btn-cloud-gpu");
  const modal = $("cloud-gpu-modal");
  if (!btnOpen || !modal) return;

  btnOpen.addEventListener("click", async () => {
    modal.classList.remove("hidden");
    setFeedback("");
    const data = await refreshCloudStatus(true);
    showPane(data?.config?.mode || "local");
  });

  on("btn-cloud-gpu-close", "click", closeCloudModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeCloudModal();
  });

  document.querySelectorAll(".cloud-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => showPane(btn.dataset.cloudMode || "local"));
  });

  on("btn-cloud-use-local", "click", async () => {
    setFeedback("Cambiando a GPU Local...");
    const res = await fetch("/api/cloud/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "local" }),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "Error cambiando a local", true);
    setFeedback("Motor en modo Local.");
    await refreshCloudStatus(false);
  });

  on("btn-cloud-gcp-auth", "click", async () => {
    setFeedback("Abriendo inicio de sesion de Google Cloud en tu navegador...");
    const res = await fetch("/api/cloud/gcp/auth", { method: "POST" });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "No se pudo iniciar sesion en gcloud", true);
    setFeedback(data.message || "Completa el inicio de sesion en tu navegador.");
  });

  on("btn-cloud-gcp-save", "click", async () => {
    setFeedback("Guardando configuracion GCP...");
    const res = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "Error guardando config", true);
    setFeedback("Configuracion GCP guardada.");
    await refreshCloudStatus(true);
  });

  on("btn-cloud-gcp-start", "click", async () => {
    setFeedback("Encendiendo VM GCP y abriendo tunel SSH...");
    await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    const res = await fetch("/api/cloud/start", { method: "POST" });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "No se pudo encender la VM", true);
    setFeedback(`VM encendida y tunel abriendose en ${data.comfy_url}... esperando a ComfyUI`);
    await refreshCloudStatus(true);
    startPolling(4000, 30);
  });

  on("btn-cloud-gcp-stop", "click", async () => {
    stopPolling();
    const btnStop = $("btn-cloud-gcp-stop");
    if (btnStop) btnStop.disabled = true;
    setFeedback("Cerrando tunel y enviando apagado a la VM GCP...");
    try {
      const res = await fetch("/api/cloud/stop", { method: "POST" });
      const data = await res.json();
      if (!res.ok) return setFeedback(data.error || "No se pudo apagar la VM", true);
      setFeedback("Apagado enviado a GCP ($0/h GPU) y motor restaurado a Local.");
      await refreshCloudStatus(true);
    } finally {
      if (btnStop) btnStop.disabled = false;
    }
  });

  on("btn-cloud-remote-probe", "click", async () => {
    const url = $("cloud-remote-url")?.value?.trim() || "";
    const auth = $("cloud-remote-auth")?.value?.trim() || "";
    setFeedback("Probando conexion...");
    const res = await fetch("/api/cloud/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, auth }),
    });
    const data = await res.json();
    if (!res.ok || !data.online) return setFeedback(data.error || "No responde el engine remoto", true);
    const gpu = data.gpu ? `${data.gpu.name} (${data.gpu.vram_total_gb} GB)` : "Conectado";
    setFeedback(`Conexion OK: ${gpu}`);
  });

  on("btn-cloud-remote-apply", "click", async () => {
    const remote_url = $("cloud-remote-url")?.value?.trim() || "";
    const remote_auth = $("cloud-remote-auth")?.value?.trim() || "";
    setFeedback("Activando engine remoto...");
    const res = await fetch("/api/cloud/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "remote", remote_url, remote_auth }),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "Error activando remoto", true);
    setFeedback(`Engine remoto activo: ${data.comfy_url}`);
    await refreshCloudStatus(false);
  });

  refreshCloudStatus(false);
}
