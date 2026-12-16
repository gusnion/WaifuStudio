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
  el.style.color = isError ? "var(--error)" : "";
}

function showPane(mode) {
  selectedPane = mode;
  setFeedback("");
  for (const m of ["local", "gcp", "runpod", "remote"]) {
    const pane = $(`cloud-pane-${m}`);
    if (pane) pane.classList.toggle("hidden", m !== mode);
  }
  document.querySelectorAll(".cloud-mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.cloudMode === mode);
  });
}

export async function openCloudModal(paneMode = null) {
  const modal = $("cloud-gpu-modal");
  if (!modal) return;
  modal.classList.remove("hidden");
  setFeedback("");
  const data = await refreshCloudStatus(true);
  showPane(paneMode || data?.config?.mode || "local");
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

  const spec = data?.configured_gpu || {};
  const isStandby = !online && (mode === "gcp" || mode === "runpod");
  const cleanSpecName = String(spec.name || "GPU")
    .replace(/NVIDIA\s+GeForce\s+/i, "")
    .replace(/NVIDIA\s+/i, "")
    .trim();
  const standbyShort = spec.name
    ? (/\d+\s*GB/i.test(cleanSpecName) || !spec.vram_gb
        ? `${cleanSpecName} (Standby)`
        : `${cleanSpecName} ${spec.vram_gb}GB (Standby)`)
    : "Standby";

  if (dot) {
    dot.classList.toggle("is-online", online);
    dot.classList.toggle("is-remote", Boolean(data?.is_remote));
    dot.classList.toggle("is-standby", isStandby);
  }
  if (label) {
    const prefix = mode === "gcp" ? "GCP" : (mode === "runpod" ? "RunPod" : (mode === "remote" ? "Nube" : "Local"));
    label.textContent = isStandby ? `${prefix}: ${standbyShort}` : `${prefix}: ${gpuShort}`;
  }
  const quickStop = $("btn-cloud-quick-stop");
  if (quickStop) {
    const showQuick = Boolean(online && (mode === "gcp" || mode === "runpod"));
    quickStop.classList.toggle("hidden", !showQuick);
  }
  if (summary) {
    if (!online) {
      if (mode === "gcp") {
        const vmState = vm.vm_state && vm.vm_state !== "UNKNOWN" ? ` · VM: ${vm.vm_state}` : "";
        summary.textContent = `Google Cloud en Standby (${standbyShort}) · Se encenderá al pulsar Generar o pulsa Encender GPU Nube${vmState}`;
      } else if (mode === "runpod") {
        summary.textContent = `RunPod en Standby (${standbyShort}) · Valida tu API Key o pulsa Generar / Encender Pod`;
      } else if (mode === "remote") {
        summary.textContent = "Servidor remoto desconectado · Comprueba la URL de ComfyUI";
      } else {
        summary.textContent = "Motor local desconectado · Inicia ComfyUI en tu PC o elige Google Cloud / RunPod";
      }
    } else {
      const gpuLabel = gpu ? `${cleanGpuName} ${gpu.vram_total_gb} GB VRAM` : "GPU Online";
      const modeLabel = mode === "gcp"
        ? "Modo GCP"
        : (mode === "runpod" ? "Modo RunPod" : (mode === "remote" ? "Modo Remoto" : "Modo Local"));
      const parts = ["Conectado", gpuLabel, modeLabel];
      if (mode === "gcp") {
        if (sess.elapsed_min > 0) {
          parts.push(`${sess.elapsed_min} min (~$${sess.estimated_usd})`);
        }
        parts.push(`Auto-apagado ${cfg.idle_shutdown_min || 20} min`);
      }
      summary.textContent = parts.join(" · ");
    }
  }

  if ($("cloud-gcp-account")) {
    const acc = data?.gcp_account || "";
    if (acc) {
      $("cloud-gcp-account").textContent = `Cuenta GCP: ${acc}`;
    } else if (vm.vm_state && vm.vm_state !== "UNKNOWN") {
      $("cloud-gcp-account").textContent = "Cuenta GCP: no conectada (usa el boton para iniciar sesion)";
    }
  }
  if ($("cloud-default-mode")) $("cloud-default-mode").value = cfg.mode || "local";
  if ($("cloud-gcp-project")) $("cloud-gcp-project").value = cfg.project_id || "";
  if ($("cloud-gcp-zone")) $("cloud-gcp-zone").value = cfg.zone || "us-east4-c";
  if ($("cloud-gcp-instance")) $("cloud-gcp-instance").value = cfg.instance_name || "waifu-gpu-l4";
  if ($("cloud-gcp-machine")) $("cloud-gcp-machine").value = cfg.machine_type || "g2-standard-12";
  if ($("cloud-gcp-prov")) $("cloud-gcp-prov").value = cfg.provisioning_model || "SPOT";
  if ($("cloud-gcp-idle")) $("cloud-gcp-idle").value = cfg.idle_shutdown_min || 20;
  if ($("cloud-runpod-pod") && cfg.runpod_pod_id) $("cloud-runpod-pod").value = cfg.runpod_pod_id;
  if ($("cloud-runpod-gpu") && cfg.runpod_gpu_type) $("cloud-runpod-gpu").value = cfg.runpod_gpu_type;
  if ($("cloud-runpod-balance") && cfg.has_runpod_key) {
    $("cloud-runpod-balance").textContent = "RunPod: API Key guardada en local (pulsa Validar para ver saldo/Pods)";
  }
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

export async function ensureCloudReadyForGenerate(onStatus) {
  let status = currentStatus;
  if (!status || status?.config?.mode === "gcp" || status?.config?.mode === "runpod") {
    status = await refreshCloudStatus(false);
  }
  const mode = status?.config?.mode || "local";
  const online = Boolean(status?.engine?.online);
  if ((mode === "gcp" || mode === "runpod") && !online) {
    onStatus?.("Encendiendo tu GPU Nube (auto-apagado de seguridad en 5 min)... espera ~30 s");
    const res = await fetch("/api/cloud/ensure_ready", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_wake_idle_min: 5 }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || "No se pudo despertar la GPU Nube");
    }
    await refreshCloudStatus(false);
    onStatus?.(data.message || "GPU Nube lista. Generando...");
  }
  return true;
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

  $("cloud-default-mode")?.addEventListener("change", async (e) => {
    const mode = e.target.value || "local";
    const res = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setFeedback(data.error || "Error cambiando modo predeterminado", true);
      return;
    }
    if (mode === "local") {
      await fetch("/api/cloud/mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: "local" }),
      });
    }
    showPane(mode);
    await refreshCloudStatus(false);
    setFeedback(`Modo predeterminado cambiado a ${mode.toUpperCase()} (Standby, $0/h).`);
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

  on("btn-cloud-gcp-quota", "click", async () => {
    setFeedback("Consultando cuota GPUS_ALL_REGIONS en GCP...");
    await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    const res = await fetch("/api/cloud/gcp/quota");
    const data = await res.json();
    if (!data.ok) return setFeedback(data.error || "No se pudo consultar la cuota", true);
    if (data.l4_ready) {
      setFeedback(`Cuota OK: GPUS_ALL_REGIONS = ${data.global_gpu_limit}. Listo para crear/encender VM L4.`);
    } else {
      setFeedback(`Cuota GPUS_ALL_REGIONS = ${data.global_gpu_limit}. Solicita subirla a 1 en: ${data.quota_url}`, true);
    }
  });

  on("btn-cloud-gcp-create", "click", async () => {
    setFeedback("Creando VM L4 en la primera zona con stock disponible (puede tardar ~1 min)...");
    await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    const res = await fetch("/api/cloud/gcp/create", { method: "POST" });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "No se pudo crear la VM", true);
    setFeedback(`VM ${data.instance_name} creada en ${data.zone}. Espera ~3-4 min a que instale ComfyUI y pulsa Encender.`);
    await refreshCloudStatus(true);
  });

  on("btn-cloud-runpod-validate", "click", async () => {
    const api_key = $("cloud-runpod-key")?.value?.trim() || "";
    setFeedback("Validando RunPod API Key...");
    const res = await fetch("/api/cloud/runpod/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key, save: true }),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "API Key de RunPod invalida", true);
    const bal = data.balance_usd != null ? `$${data.balance_usd}` : "OK";
    const pods = (data.pods || []).map((p) => `${p.id} (${p.desiredStatus})`).join(", ") || "ninguno";
    if ($("cloud-runpod-balance")) $("cloud-runpod-balance").textContent = `RunPod conectado · Saldo: ${bal} · Pods: ${pods}`;
    if (data.pods?.length && $("cloud-runpod-pod") && !$("cloud-runpod-pod").value) {
      $("cloud-runpod-pod").value = data.pods[0].id;
    }
    setFeedback(`RunPod conectado. Saldo: ${bal}`);
  });

  on("btn-cloud-runpod-start", "click", async () => {
    const api_key = $("cloud-runpod-key")?.value?.trim() || "";
    const pod_id = $("cloud-runpod-pod")?.value?.trim() || "";
    const gpu_type = $("cloud-runpod-gpu")?.value || "NVIDIA GeForce RTX 4090";
    setFeedback(pod_id ? `Encendiendo Pod ${pod_id}...` : `Creando Pod RunPod (${gpu_type})...`);
    const res = await fetch("/api/cloud/runpod/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key, pod_id, gpu_type, create_if_missing: !pod_id }),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "No se pudo iniciar Pod RunPod", true);
    if ($("cloud-runpod-pod") && data.pod_id) $("cloud-runpod-pod").value = data.pod_id;
    setFeedback(`Pod ${data.pod_id} activo en ${data.comfy_url}`);
    await refreshCloudStatus(false);
    startPolling(4000, 30);
  });

  on("btn-cloud-runpod-stop", "click", async () => {
    stopPolling();
    setFeedback("Apagando Pod RunPod...");
    const res = await fetch("/api/cloud/runpod/stop", { method: "POST" });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "No se pudo apagar el Pod", true);
    setFeedback("Pod RunPod detenido ($0/h GPU) y motor restaurado a Local.");
    await refreshCloudStatus(false);
  });

  on("btn-cloud-quick-stop", "click", async () => {
    const mode = currentStatus?.config?.mode;
    const endpoint = mode === "runpod" ? "/api/cloud/runpod/stop" : "/api/cloud/stop";
    stopPolling();
    await fetch(endpoint, { method: "POST" });
    await refreshCloudStatus(false);
  });

  on("btn-cloud-gcp-save", "click", async () => {
    setFeedback("Guardando configuracion GCP...");
    const res = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...collectGcpConfig(), mode: "gcp" }),
    });
    const data = await res.json();
    if (!res.ok) return setFeedback(data.error || "Error guardando config", true);
    setFeedback("Configuracion GCP guardada · Modo GCP activo en Standby (sin coste hasta encender o generar).");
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
