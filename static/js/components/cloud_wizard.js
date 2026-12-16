// Asistente inicial "Local vs Mi Nube Privada" (T30-03).

import { $, on } from "../dom.js";
import { openCloudModal } from "./cloud_gpu.js";

export function openCloudWizard() {
  const modal = $("cloud-wizard-modal");
  if (modal) modal.classList.remove("hidden");
}

export function closeCloudWizard() {
  const modal = $("cloud-wizard-modal");
  if (modal) modal.classList.add("hidden");
}

export function initCloudWizard() {
  const modal = $("cloud-wizard-modal");
  if (!modal) return;

  on("btn-cloud-wizard-close", "click", async () => {
    closeCloudWizard();
    fetch("/api/cloud/wizard/complete", { method: "POST" }).catch(() => {});
  });

  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeCloudWizard();
  });

  on("btn-open-cloud-wizard", "click", () => {
    const gpuModal = $("cloud-gpu-modal");
    if (gpuModal) gpuModal.classList.add("hidden");
    openCloudWizard();
  });

  document.querySelectorAll(".cloud-wizard-card").forEach((card) => {
    card.addEventListener("click", async () => {
      const choice = card.dataset.wizardChoice || "local";
      closeCloudWizard();
      fetch("/api/cloud/wizard/complete", { method: "POST" }).catch(() => {});
      await openCloudModal(choice);
    });
  });
}
