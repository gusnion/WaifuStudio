// WaifuStudio — Tour Guiado Interactivo (Spotlight / Coachmarks de 4 pasos)

import { $ } from "../dom.js";

const TOUR_DONE_KEY = "waifu.tour_done.v1";

const TOUR_STEPS = [
  {
    selector: "#btn-cloud-gpu",
    title: "1. Elige tu GPU",
    body: "Decide si generarás en tu PC local o en tu propia GPU en la nube (Google Cloud, RunPod o Vast.ai).",
  },
  {
    selector: "#btn-model-hub",
    title: "2. Descarga tu primer modelo",
    body: "Abre Modelos para buscar en Civitai y HuggingFace e instalar en 1 clic. El semáforo te avisa si corre en tu GPU.",
    extraLabel: "Abrir Modelos",
    onExtra: () => {
      $("btn-model-hub")?.click();
    },
  },
  {
    selector: "#prompt-general",
    title: "3. Describe tu escena",
    body: "Escribe lo que imaginas (puedes usar comodines como {sunset|night}) o pulsa Generar prompt para que el asistente IA lo convierta en tags.",
    ensureImageTab: true,
  },
  {
    selector: "#btn-generate",
    title: "4. ¡Crea tu primera imagen!",
    body: "Pulsa Generar y verás el resultado en el lienzo central. Tu galería y personajes siempre se quedan privados en tu PC.",
    ensureImageTab: true,
  },
];

let overlayEl = null;
let spotlightEl = null;
let cardEl = null;
let activeStep = 0;
let resizeHandler = null;
let keyHandler = null;

function markTourDone() {
  try {
    localStorage.setItem(TOUR_DONE_KEY, "1");
  } catch (_) {}
}

function closeTour({ persist = true } = {}) {
  if (persist) markTourDone();
  if (resizeHandler) {
    window.removeEventListener("resize", resizeHandler);
    window.removeEventListener("scroll", resizeHandler, true);
    resizeHandler = null;
  }
  if (keyHandler) {
    document.removeEventListener("keydown", keyHandler);
    keyHandler = null;
  }
  if (overlayEl) {
    overlayEl.remove();
    overlayEl = null;
    spotlightEl = null;
    cardEl = null;
  }
}

function ensureDom() {
  if (overlayEl) return;
  overlayEl = document.createElement("div");
  overlayEl.id = "waifu-tour-overlay";
  overlayEl.className = "waifu-tour-overlay";
  overlayEl.setAttribute("role", "dialog");
  overlayEl.setAttribute("aria-modal", "true");
  overlayEl.addEventListener("click", (e) => {
    if (e.target === overlayEl) {
      e.stopPropagation();
    }
  });

  spotlightEl = document.createElement("div");
  spotlightEl.className = "waifu-tour-spotlight";

  cardEl = document.createElement("div");
  cardEl.className = "waifu-tour-card";

  overlayEl.append(spotlightEl, cardEl);
  document.body.appendChild(overlayEl);
}

function positionStep(step) {
  if (!overlayEl || !spotlightEl || !cardEl) return;
  if (step.ensureImageTab) {
    const panelImg = $("panel-image");
    if (panelImg && !panelImg.classList.contains("active")) {
      $("tab-image")?.click();
    }
    if (panelImg && panelImg.classList.contains("left-collapsed")) {
      $("btn-img-collapse-left")?.click();
    }
  }

  const target = document.querySelector(step.selector);
  const rect = target ? target.getBoundingClientRect() : null;
  const hasRect = rect && rect.width > 0 && rect.height > 0;

  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 6;

  if (hasRect) {
    const left = Math.max(4, rect.left - pad);
    const top = Math.max(4, rect.top - pad);
    const width = Math.min(vw - left - 4, rect.width + pad * 2);
    const height = Math.min(vh - top - 4, rect.height + pad * 2);
    spotlightEl.style.display = "block";
    spotlightEl.style.left = `${left}px`;
    spotlightEl.style.top = `${top}px`;
    spotlightEl.style.width = `${width}px`;
    spotlightEl.style.height = `${height}px`;
  } else {
    spotlightEl.style.display = "none";
  }

  const cardRect = cardEl.getBoundingClientRect();
  const cw = cardRect.width || 340;
  const ch = cardRect.height || 180;
  let cardLeft = (vw - cw) / 2;
  let cardTop = (vh - ch) / 2;

  if (hasRect) {
    const spaceBelow = vh - (rect.bottom + pad);
    const spaceAbove = rect.top - pad;
    if (spaceBelow >= ch + 16) {
      cardTop = rect.bottom + pad + 12;
      cardLeft = rect.left;
    } else if (spaceAbove >= ch + 16) {
      cardTop = rect.top - pad - ch - 12;
      cardLeft = rect.left;
    } else if (vw - (rect.right + pad) >= cw + 18) {
      cardLeft = rect.right + pad + 12;
      cardTop = rect.top;
    } else if (rect.left - pad >= cw + 18) {
      cardLeft = rect.left - pad - cw - 12;
      cardTop = rect.top;
    }
  }

  cardLeft = Math.max(12, Math.min(vw - cw - 12, cardLeft));
  cardTop = Math.max(12, Math.min(vh - ch - 12, cardTop));
  cardEl.style.left = `${cardLeft}px`;
  cardEl.style.top = `${cardTop}px`;
}

function renderStep() {
  if (!cardEl) return;
  const step = TOUR_STEPS[activeStep] || TOUR_STEPS[0];
  const total = TOUR_STEPS.length;
  const isFirst = activeStep === 0;
  const isLast = activeStep === total - 1;

  cardEl.replaceChildren();

  const head = document.createElement("div");
  head.className = "waifu-tour-head";
  const title = document.createElement("strong");
  title.className = "waifu-tour-title";
  title.textContent = step.title;
  const count = document.createElement("span");
  count.className = "waifu-tour-count";
  count.textContent = `${activeStep + 1} / ${total}`;
  head.append(title, count);

  const body = document.createElement("p");
  body.className = "waifu-tour-body";
  body.textContent = step.body;

  const actions = document.createElement("div");
  actions.className = "waifu-tour-actions";

  const skipBtn = document.createElement("button");
  skipBtn.type = "button";
  skipBtn.className = "waifu-tour-skip";
  skipBtn.textContent = "Saltar";
  skipBtn.addEventListener("click", () => closeTour({ persist: true }));

  const rightBtns = document.createElement("div");
  rightBtns.className = "waifu-tour-nav";

  if (step.extraLabel && typeof step.onExtra === "function") {
    const extraBtn = document.createElement("button");
    extraBtn.type = "button";
    extraBtn.textContent = step.extraLabel;
    extraBtn.addEventListener("click", () => {
      closeTour({ persist: true });
      step.onExtra();
    });
    rightBtns.appendChild(extraBtn);
  }

  const prevBtn = document.createElement("button");
  prevBtn.type = "button";
  prevBtn.textContent = "Anterior";
  prevBtn.disabled = isFirst;
  prevBtn.addEventListener("click", () => {
    if (activeStep > 0) {
      activeStep -= 1;
      renderStep();
    }
  });

  const nextBtn = document.createElement("button");
  nextBtn.type = "button";
  nextBtn.className = "primary";
  nextBtn.textContent = isLast ? "¡Empezar!" : "Siguiente";
  nextBtn.addEventListener("click", () => {
    if (isLast) {
      closeTour({ persist: true });
    } else {
      activeStep += 1;
      renderStep();
    }
  });

  rightBtns.append(prevBtn, nextBtn);
  actions.append(skipBtn, rightBtns);
  cardEl.append(head, body, actions);

  positionStep(step);
}

export function startOnboardingTour(force = true) {
  if (!force) {
    try {
      if (localStorage.getItem(TOUR_DONE_KEY) === "1") return;
    } catch (_) {}
  }
  closeTour({ persist: false });
  activeStep = 0;
  ensureDom();
  renderStep();

  resizeHandler = () => {
    const step = TOUR_STEPS[activeStep];
    if (step) positionStep(step);
  };
  window.addEventListener("resize", resizeHandler);
  window.addEventListener("scroll", resizeHandler, true);

  keyHandler = (e) => {
    if (e.key === "Escape") closeTour({ persist: true });
  };
  document.addEventListener("keydown", keyHandler);
}

export function initOnboardingTour() {
  const replayBtn = $("btn-replay-tour");
  if (replayBtn && replayBtn.dataset.tourBound !== "1") {
    replayBtn.dataset.tourBound = "1";
    replayBtn.addEventListener("click", () => {
      startOnboardingTour(true);
    });
  }

  let done = false;
  try {
    done = localStorage.getItem(TOUR_DONE_KEY) === "1";
  } catch (_) {}

  if (!done) {
    setTimeout(() => startOnboardingTour(false), 600);
  }
}
