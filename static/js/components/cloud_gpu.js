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

function updatePaneActionState() {
  const activeMode = currentStatus?.config?.mode || "local";
  const online = Boolean(currentStatus?.engine?.online);
  const btnDefault = $("btn-cloud-set-default");
  if (btnDefault) {
    const isCurrent = selectedPane === activeMode;
    btnDefault.disabled = isCurrent;
    btnDefault.textContent = isCurrent ? "✓ Predeterminada" : "Usar como predeterminada";
    btnDefault.classList.toggle("is-current-default", isCurrent);
  }
  const btnLocal = $("btn-cloud-use-local");
  if (btnLocal) {
    btnLocal.classList.toggle("hidden", activeMode === "local");
  }
  const btnLocalStop = $("btn-cloud-local-stop");
  if (btnLocalStop) {
    btnLocalStop.disabled = !online || activeMode !== "local";
  }
}

async function runLockedAction(btnId, fn, fallbackError = "Error de conexión con el servidor") {
  const btn = $(btnId);
  if (btn?.disabled) return;
  if (btn) btn.disabled = true;
  try {
    await fn();
  } catch (err) {
    setFeedback(err?.message || fallbackError, true);
  } finally {
    if (btn) btn.disabled = false;
    updatePaneActionState();
  }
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
  updatePaneActionState();
}

function updateStepper(stepperId, stateMap) {
  const stepper = $(stepperId);
  if (!stepper) return;
  const pills = stepper.querySelectorAll(".v3-step-pill");
  pills.forEach((pill, idx) => {
    const step = pill.dataset.step;
    const done = Boolean(stateMap?.[step]);
    pill.classList.toggle("is-done", done);
    const numEl = pill.querySelector("span");
    if (numEl) numEl.textContent = done ? "✓" : String(idx + 1);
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
  const standbyGpuName = spec.name
    ? (/\d+\s*GB/i.test(cleanSpecName) || !spec.vram_gb
        ? cleanSpecName
        : `${cleanSpecName} ${spec.vram_gb}GB`)
    : "GPU Nube";
  const standbyShort = spec.name ? `${standbyGpuName} (Standby)` : "Standby";

  if (dot) {
    dot.classList.toggle("is-online", online);
    dot.classList.toggle("is-remote", Boolean(data?.is_remote));
    dot.classList.toggle("is-standby", isStandby);
  }
  const summaryDot = $("cloud-summary-dot");
  if (summaryDot) {
    summaryDot.classList.toggle("is-online", online);
    summaryDot.classList.toggle("is-remote", Boolean(data?.is_remote));
    summaryDot.classList.toggle("is-standby", isStandby);
  }
  if (label) {
    const prefix = mode === "gcp" ? "GCP" : (mode === "runpod" ? "RunPod" : (mode === "remote" ? "Nube" : "Local"));
    label.textContent = isStandby ? `${prefix}: ${standbyShort}` : `${prefix}: ${gpuShort}`;
  }
  document.querySelectorAll(".cloud-mode-btn .v3-active-pill").forEach((pill) => {
    const btn = pill.closest(".cloud-mode-btn");
    pill.classList.toggle("hidden", btn?.dataset.cloudMode !== mode);
  });
  const quickStop = $("btn-cloud-quick-stop");
  if (quickStop) {
    const showQuick = Boolean(online && (mode === "gcp" || mode === "runpod"));
    quickStop.classList.toggle("hidden", !showQuick);
  }
  if (summary) {
    let summaryText = "";
    if (!online) {
      if (mode === "gcp") {
        summaryText = `GCP · ${standbyGpuName} en espera (se enciende al generar)`;
      } else if (mode === "runpod") {
        summaryText = `RunPod · ${standbyGpuName} en espera`;
      } else if (mode === "remote") {
        summaryText = "Servidor externo desconectado · Revisa la dirección";
      } else {
        summaryText = "Tu PC sin motor activo · Inicia ComfyUI o usa Nube";
      }
    } else {
      const gpuLabel = gpu ? `${cleanGpuName} ${gpu.vram_total_gb} GB VRAM` : "GPU lista";
      const modeLabel = mode === "gcp"
        ? "Google Cloud"
        : (mode === "runpod" ? "RunPod" : (mode === "remote" ? "Otra Nube" : "Mi PC"));
      const parts = ["Conectado", gpuLabel, modeLabel];
      if (mode === "gcp") {
        if (sess.elapsed_min > 0) {
          parts.push(`${sess.elapsed_min} min (~$${sess.estimated_usd})`);
        }
        parts.push(`Auto-apagado ${cfg.idle_shutdown_min || 20} min`);
      }
      summaryText = parts.join(" · ");
    }
    summary.textContent = summaryText;
    summary.title = summaryText;
  }

  const gcpExists = vm.vm_state === "RUNNING" || vm.vm_state === "TERMINATED";
  updateStepper("gcp-stepper", {
    account: Boolean(data?.gcp_account),
    vm: gcpExists,
    online: mode === "gcp" && online,
  });
  if ($("btn-cloud-gcp-create")) {
    $("btn-cloud-gcp-create").classList.toggle("hidden", gcpExists);
  }
  updateStepper("runpod-stepper", {
    account: Boolean(cfg.has_runpod_key),
    vm: Boolean(cfg.runpod_pod_id),
    online: mode === "runpod" && online,
  });

  if ($("cloud-gcp-account")) {
    const acc = data?.gcp_account || "";
    if (acc) {
      $("cloud-gcp-account").textContent = `Cuenta conectada: ${acc}`;
    } else if (vm.vm_state && vm.vm_state !== "UNKNOWN") {
      $("cloud-gcp-account").textContent = "Cuenta GCP no conectada";
    }
  }
  if ($("cloud-gcp-project")) $("cloud-gcp-project").value = cfg.project_id || "";
  if ($("cloud-gcp-zone")) $("cloud-gcp-zone").value = cfg.zone || "us-east4-c";
  if ($("cloud-gcp-instance")) $("cloud-gcp-instance").value = cfg.instance_name || "waifu-gpu-l4";
  if ($("cloud-gcp-machine")) $("cloud-gcp-machine").value = cfg.machine_type || "g2-standard-12";
  if ($("cloud-gcp-prov")) $("cloud-gcp-prov").value = cfg.provisioning_model || "SPOT";
  if ($("cloud-gcp-idle")) $("cloud-gcp-idle").value = cfg.idle_shutdown_min || 20;
  if ($("cloud-runpod-pod") && cfg.runpod_pod_id) $("cloud-runpod-pod").value = cfg.runpod_pod_id;
  if ($("cloud-runpod-gpu") && cfg.runpod_gpu_type) $("cloud-runpod-gpu").value = cfg.runpod_gpu_type;
  if ($("cloud-runpod-balance") && cfg.has_runpod_key) {
    $("cloud-runpod-balance").textContent = "RunPod conectado · API Key guardada en local";
  }
  if ($("cloud-remote-url") && cfg.remote_url) $("cloud-remote-url").value = cfg.remote_url;
  updatePaneActionState();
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
  if (!status || status?.config?.mode === "gcp" || status?.config?.mode === "runpod" || status?.config?.mode === "local") {
    status = await refreshCloudStatus(false);
  }
  const mode = status?.config?.mode || "local";
  const online = Boolean(status?.engine?.online);
  if ((mode === "gcp" || mode === "runpod" || mode === "local") && !online) {
    onStatus?.(
      mode === "local"
        ? "Iniciando motor local en tu PC..."
        : "Encendiendo tu GPU Nube (auto-apagado de seguridad en 5 min)... espera ~30 s"
    );
    const res = await fetch("/api/cloud/ensure_ready", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_wake_idle_min: 5 }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || "No se pudo despertar la GPU");
    }
    if (data.woke) {
      await refreshCloudStatus(false);
      onStatus?.(data.message || "Motor listo. Generando...");
    }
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
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      closeCloudModal();
    }
  });

  document.querySelectorAll(".cloud-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => showPane(btn.dataset.cloudMode || "local"));
  });

  on("btn-cloud-set-default", "click", () => runLockedAction("btn-cloud-set-default", async () => {
    const mode = selectedPane || "local";
    const res = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return setFeedback(data.error || "Error guardando modo predeterminado", true);
    }
    if (mode === "local") {
      const mRes = await fetch("/api/cloud/mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: "local" }),
      });
      if (!mRes.ok) {
        const mData = await mRes.json().catch(() => ({}));
        return setFeedback(mData.error || "Error cambiando a modo local", true);
      }
    }
    await refreshCloudStatus(false);
    const names = { local: "Mi PC", gcp: "Google Cloud", runpod: "RunPod", remote: "Otra Nube" };
    const suffix = (mode === "gcp" || mode === "runpod") ? " (Standby, $0/h)" : "";
    setFeedback(`Modo predeterminado: ${names[mode] || mode.toUpperCase()}${suffix}`);
  }));

  on("btn-cloud-use-local", "click", () => runLockedAction("btn-cloud-use-local", async () => {
    setFeedback("Cambiando a GPU Local...");
    const res = await fetch("/api/cloud/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "local" }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "Error cambiando a local", true);
    setFeedback("Motor en modo Local.");
    await refreshCloudStatus(false);
  }));

  on("btn-cloud-local-start", "click", () => runLockedAction("btn-cloud-local-start", async () => {
    setFeedback("Iniciando ComfyUI en tu PC...");
    const res = await fetch("/api/cloud/local/start", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo iniciar motor local", true);
    setFeedback(data.message || "Iniciando ComfyUI en tu PC...");
    await refreshCloudStatus(false);
    startPolling(3000, 25);
  }));

  on("btn-cloud-local-stop", "click", () => runLockedAction("btn-cloud-local-stop", async () => {
    stopPolling();
    setFeedback("Apagando motor local...");
    const res = await fetch("/api/cloud/local/stop", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo apagar motor local", true);
    setFeedback("Motor local detenido.");
    await refreshCloudStatus(false);
  }));

  on("btn-cloud-gcp-auth", "click", () => runLockedAction("btn-cloud-gcp-auth", async () => {
    setFeedback("Abriendo inicio de sesion de Google Cloud en tu navegador...");
    const res = await fetch("/api/cloud/gcp/auth", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo iniciar sesion en gcloud", true);
    setFeedback(data.message || "Completa el inicio de sesion en tu navegador.");
  }));

  on("btn-cloud-gcp-quota", "click", () => runLockedAction("btn-cloud-gcp-quota", async () => {
    setFeedback("Consultando cuota GPUS_ALL_REGIONS en GCP...");
    const cfgRes = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    if (!cfgRes.ok) {
      const cfgData = await cfgRes.json().catch(() => ({}));
      return setFeedback(cfgData.error || "Error guardando config GCP", true);
    }
    const res = await fetch("/api/cloud/gcp/quota");
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) return setFeedback(data.error || "No se pudo consultar la cuota", true);
    if (data.l4_ready) {
      setFeedback(`Cuota OK: GPUS_ALL_REGIONS = ${data.global_gpu_limit}. Listo para crear/encender VM L4.`);
    } else {
      setFeedback(`Cuota GPUS_ALL_REGIONS = ${data.global_gpu_limit}. Solicita subirla a 1 en: ${data.quota_url}`, true);
    }
  }));

  on("btn-cloud-gcp-create", "click", () => runLockedAction("btn-cloud-gcp-create", async () => {
    setFeedback("Creando VM L4 en la primera zona con stock disponible (puede tardar ~1 min)...");
    const cfgRes = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    if (!cfgRes.ok) {
      const cfgData = await cfgRes.json().catch(() => ({}));
      return setFeedback(cfgData.error || "Error guardando config GCP", true);
    }
    const res = await fetch("/api/cloud/gcp/create", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo crear la VM", true);
    setFeedback(`VM ${data.instance_name} creada en ${data.zone}. Espera ~3-4 min a que instale ComfyUI y pulsa Encender.`);
    await refreshCloudStatus(true);
  }));

  on("btn-cloud-runpod-validate", "click", () => runLockedAction("btn-cloud-runpod-validate", async () => {
    const api_key = $("cloud-runpod-key")?.value?.trim() || "";
    setFeedback("Validando RunPod API Key...");
    const res = await fetch("/api/cloud/runpod/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key, save: true }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "API Key de RunPod invalida", true);
    const bal = data.balance_usd != null ? `$${data.balance_usd}` : "OK";
    const pods = (data.pods || []).map((p) => `${p.id} (${p.desiredStatus})`).join(", ") || "ninguno";
    if ($("cloud-runpod-balance")) $("cloud-runpod-balance").textContent = `RunPod conectado · Saldo: ${bal} · Pods: ${pods}`;
    if (data.pods?.length && $("cloud-runpod-pod") && !$("cloud-runpod-pod").value) {
      $("cloud-runpod-pod").value = data.pods[0].id;
    }
    setFeedback(`RunPod conectado. Saldo: ${bal}`);
  }));

  on("btn-cloud-runpod-start", "click", () => runLockedAction("btn-cloud-runpod-start", async () => {
    const api_key = $("cloud-runpod-key")?.value?.trim() || "";
    const pod_id = $("cloud-runpod-pod")?.value?.trim() || "";
    const gpu_type = $("cloud-runpod-gpu")?.value || "NVIDIA GeForce RTX 4090";
    setFeedback(pod_id ? `Encendiendo Pod ${pod_id}...` : `Creando Pod RunPod (${gpu_type})...`);
    const res = await fetch("/api/cloud/runpod/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key, pod_id, gpu_type, create_if_missing: !pod_id }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo iniciar Pod RunPod", true);
    if ($("cloud-runpod-pod") && data.pod_id) $("cloud-runpod-pod").value = data.pod_id;
    setFeedback(`Pod ${data.pod_id} activo en ${data.comfy_url}`);
    await refreshCloudStatus(false);
    startPolling(4000, 30);
  }));

  on("btn-cloud-runpod-stop", "click", () => runLockedAction("btn-cloud-runpod-stop", async () => {
    stopPolling();
    setFeedback("Apagando Pod RunPod...");
    const res = await fetch("/api/cloud/runpod/stop", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo apagar el Pod", true);
    setFeedback("Pod RunPod detenido ($0/h GPU) y motor restaurado a Local.");
    await refreshCloudStatus(false);
  }));

  on("btn-cloud-quick-stop", "click", () => runLockedAction("btn-cloud-quick-stop", async () => {
    const mode = currentStatus?.config?.mode;
    const endpoint = mode === "runpod" ? "/api/cloud/runpod/stop" : "/api/cloud/stop";
    stopPolling();
    const res = await fetch(endpoint, { method: "POST" });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      return setFeedback(data.error || "No se pudo detener la GPU nube", true);
    }
    await refreshCloudStatus(false);
  }));

  on("btn-cloud-gcp-save", "click", () => runLockedAction("btn-cloud-gcp-save", async () => {
    setFeedback("Guardando configuracion GCP...");
    const res = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...collectGcpConfig(), mode: "gcp" }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "Error guardando config", true);
    setFeedback("Configuracion GCP guardada · Modo GCP activo en Standby (sin coste hasta encender o generar).");
    await refreshCloudStatus(true);
  }));

  on("btn-cloud-gcp-start", "click", () => runLockedAction("btn-cloud-gcp-start", async () => {
    setFeedback("Encendiendo VM GCP y abriendo tunel SSH...");
    const cfgRes = await fetch("/api/cloud/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectGcpConfig()),
    });
    if (!cfgRes.ok) {
      const cfgData = await cfgRes.json().catch(() => ({}));
      return setFeedback(cfgData.error || "Error guardando config GCP", true);
    }
    const res = await fetch("/api/cloud/start", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo encender la VM", true);
    setFeedback(`VM encendida y tunel abriendose en ${data.comfy_url}... esperando a ComfyUI`);
    await refreshCloudStatus(true);
    startPolling(4000, 30);
  }));

  on("btn-cloud-gcp-stop", "click", () => runLockedAction("btn-cloud-gcp-stop", async () => {
    stopPolling();
    setFeedback("Cerrando tunel y enviando apagado a la VM GCP...");
    const res = await fetch("/api/cloud/stop", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "No se pudo apagar la VM", true);
    setFeedback("Apagado enviado a GCP ($0/h GPU) y motor restaurado a Local.");
    await refreshCloudStatus(true);
  }));

  on("btn-cloud-remote-probe", "click", () => runLockedAction("btn-cloud-remote-probe", async () => {
    const url = $("cloud-remote-url")?.value?.trim() || "";
    const auth = $("cloud-remote-auth")?.value?.trim() || "";
    setFeedback("Probando conexion...");
    const res = await fetch("/api/cloud/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, auth }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.online) return setFeedback(data.error || "No responde el engine remoto", true);
    const gpu = data.gpu ? `${data.gpu.name} (${data.gpu.vram_total_gb} GB)` : "Conectado";
    setFeedback(`Conexion OK: ${gpu}`);
  }));

  on("btn-cloud-remote-apply", "click", () => runLockedAction("btn-cloud-remote-apply", async () => {
    const remote_url = $("cloud-remote-url")?.value?.trim() || "";
    const remote_auth = $("cloud-remote-auth")?.value?.trim() || "";
    setFeedback("Activando engine remoto...");
    const res = await fetch("/api/cloud/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "remote", remote_url, remote_auth }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setFeedback(data.error || "Error activando remoto", true);
    setFeedback(`Engine remoto activo: ${data.comfy_url}`);
    await refreshCloudStatus(false);
  }));

  refreshCloudStatus(false);
}
