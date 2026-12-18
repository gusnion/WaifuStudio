// WaifuStudio — Pincel Interactivo de Máscara HTML5 Canvas (0 dependencias externas)

import { $ } from "../dom.js";

const MAX_UNDO = 15;
let onApplyCallback = null;
let undoStack = [];
let tool = "brush";
let brushSize = 32;
let drawing = false;
let lastPoint = null;
let naturalWidth = 0;
let naturalHeight = 0;

function updateUndoButton() {
  const btn = $("btn-mask-undo");
  if (btn) btn.disabled = undoStack.length === 0;
}

function updateToolButtons() {
  const brushBtn = $("btn-mask-brush");
  const eraserBtn = $("btn-mask-eraser");
  if (brushBtn) brushBtn.classList.toggle("primary", tool === "brush");
  if (eraserBtn) eraserBtn.classList.toggle("primary", tool === "eraser");
}

function pushUndoSnapshot() {
  const drawCanvas = $("mask-draw-canvas");
  if (!drawCanvas || !drawCanvas.width || !drawCanvas.height) return;
  const ctx = drawCanvas.getContext("2d");
  if (!ctx) return;
  try {
    const snap = ctx.getImageData(0, 0, drawCanvas.width, drawCanvas.height);
    undoStack.push(snap);
    if (undoStack.length > MAX_UNDO) {
      undoStack.shift();
    }
    updateUndoButton();
  } catch (_) {}
}

function canvasPoint(canvas, event) {
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return { x: 0, y: 0 };
  return {
    x: ((event.clientX - rect.left) / rect.width) * canvas.width,
    y: ((event.clientY - rect.top) / rect.height) * canvas.height,
  };
}

function drawSegment(ctx, from, to) {
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.lineWidth = brushSize;
  if (tool === "eraser") {
    ctx.globalCompositeOperation = "destination-out";
    ctx.strokeStyle = "rgba(0, 0, 0, 1)";
  } else {
    ctx.globalCompositeOperation = "source-over";
    ctx.strokeStyle = "#e0567a";
  }
  ctx.beginPath();
  ctx.moveTo(from.x, from.y);
  ctx.lineTo(to.x, to.y);
  ctx.stroke();
  ctx.restore();
}

export function closeMaskPainter() {
  const modal = $("mask-painter-modal");
  if (modal) modal.classList.add("hidden");
  drawing = false;
  lastPoint = null;
  onApplyCallback = null;
}

function exportMaskDataUrl() {
  const drawCanvas = $("mask-draw-canvas");
  if (!drawCanvas || !drawCanvas.width || !drawCanvas.height) return null;
  const w = drawCanvas.width;
  const h = drawCanvas.height;
  const drawCtx = drawCanvas.getContext("2d");
  if (!drawCtx) return null;

  const src = drawCtx.getImageData(0, 0, w, h);
  const outCanvas = document.createElement("canvas");
  outCanvas.width = w;
  outCanvas.height = h;
  const outCtx = outCanvas.getContext("2d");
  if (!outCtx) return null;

  const outImg = outCtx.createImageData(w, h);
  const s = src.data;
  const d = outImg.data;
  for (let i = 0; i < s.length; i += 4) {
    const painted = s[i + 3] > 10;
    const v = painted ? 255 : 0;
    d[i] = v;
    d[i + 1] = v;
    d[i + 2] = v;
    d[i + 3] = 255;
  }
  outCtx.putImageData(outImg, 0, 0);
  return outCanvas.toDataURL("image/png");
}

function loadExistingMask(existingMaskUrl, w, h) {
  const drawCanvas = $("mask-draw-canvas");
  if (!drawCanvas || !existingMaskUrl) return;
  const drawCtx = drawCanvas.getContext("2d");
  if (!drawCtx) return;

  const maskImg = new Image();
  maskImg.onload = () => {
    const tmp = document.createElement("canvas");
    tmp.width = w;
    tmp.height = h;
    const tctx = tmp.getContext("2d");
    if (!tctx) return;
    tctx.drawImage(maskImg, 0, 0, w, h);
    const imgData = tctx.getImageData(0, 0, w, h);
    const px = imgData.data;
    const overlay = drawCtx.createImageData(w, h);
    const out = overlay.data;
    for (let i = 0; i < px.length; i += 4) {
      if (px[i] > 127 && px[i + 3] > 10) {
        out[i] = 224;
        out[i + 1] = 86;
        out[i + 2] = 122;
        out[i + 3] = 255;
      }
    }
    drawCtx.putImageData(overlay, 0, 0);
  };
  maskImg.src = existingMaskUrl;
}

export function openMaskPainter({ imageUrl, existingMaskUrl = null, onApply = null } = {}) {
  const modal = $("mask-painter-modal");
  const bgCanvas = $("mask-bg-canvas");
  const drawCanvas = $("mask-draw-canvas");
  if (!modal || !bgCanvas || !drawCanvas || !imageUrl) return;

  onApplyCallback = typeof onApply === "function" ? onApply : null;
  undoStack = [];
  updateUndoButton();
  tool = "brush";
  updateToolButtons();

  const img = new Image();
  img.onload = () => {
    naturalWidth = img.naturalWidth || img.width || 1024;
    naturalHeight = img.naturalHeight || img.height || 1024;
    bgCanvas.width = naturalWidth;
    bgCanvas.height = naturalHeight;
    drawCanvas.width = naturalWidth;
    drawCanvas.height = naturalHeight;

    const bgCtx = bgCanvas.getContext("2d");
    const drawCtx = drawCanvas.getContext("2d");
    if (bgCtx) {
      bgCtx.clearRect(0, 0, naturalWidth, naturalHeight);
      bgCtx.drawImage(img, 0, 0, naturalWidth, naturalHeight);
    }
    if (drawCtx) {
      drawCtx.clearRect(0, 0, naturalWidth, naturalHeight);
    }
    if (existingMaskUrl) {
      loadExistingMask(existingMaskUrl, naturalWidth, naturalHeight);
    }
    modal.classList.remove("hidden");
  };
  img.src = imageUrl;
}

export function initMaskPainter() {
  const modal = $("mask-painter-modal");
  const drawCanvas = $("mask-draw-canvas");
  if (!modal || !drawCanvas || modal.dataset.bound === "1") return;
  modal.dataset.bound = "1";

  const sizeSlider = $("mask-size-slider");
  const sizeOut = $("mask-size-value");
  if (sizeSlider) {
    brushSize = Number(sizeSlider.value) || 32;
    if (sizeOut) sizeOut.textContent = String(brushSize);
    sizeSlider.addEventListener("input", () => {
      brushSize = Math.max(8, Math.min(120, Number(sizeSlider.value) || 32));
      if (sizeOut) sizeOut.textContent = String(brushSize);
    });
  }

  $("btn-mask-brush")?.addEventListener("click", () => {
    tool = "brush";
    updateToolButtons();
  });

  $("btn-mask-eraser")?.addEventListener("click", () => {
    tool = "eraser";
    updateToolButtons();
  });

  $("btn-mask-undo")?.addEventListener("click", () => {
    const ctx = drawCanvas.getContext("2d");
    if (!ctx || !undoStack.length) return;
    const prev = undoStack.pop();
    ctx.putImageData(prev, 0, 0);
    updateUndoButton();
  });

  $("btn-mask-clear")?.addEventListener("click", () => {
    const ctx = drawCanvas.getContext("2d");
    if (!ctx) return;
    pushUndoSnapshot();
    ctx.clearRect(0, 0, drawCanvas.width, drawCanvas.height);
  });

  $("btn-mask-close")?.addEventListener("click", closeMaskPainter);
  $("btn-mask-cancel")?.addEventListener("click", closeMaskPainter);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeMaskPainter();
  });

  $("btn-mask-apply")?.addEventListener("click", () => {
    const dataUrl = exportMaskDataUrl();
    const cb = onApplyCallback;
    closeMaskPainter();
    if (cb && dataUrl) cb(dataUrl);
  });

  drawCanvas.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    e.preventDefault();
    const ctx = drawCanvas.getContext("2d");
    if (!ctx) return;
    pushUndoSnapshot();
    drawing = true;
    try {
      drawCanvas.setPointerCapture(e.pointerId);
    } catch (_) {}
    const pt = canvasPoint(drawCanvas, e);
    lastPoint = pt;
    drawSegment(ctx, pt, pt);
  });

  drawCanvas.addEventListener("pointermove", (e) => {
    if (!drawing || !lastPoint) return;
    e.preventDefault();
    const ctx = drawCanvas.getContext("2d");
    if (!ctx) return;
    const pt = canvasPoint(drawCanvas, e);
    drawSegment(ctx, lastPoint, pt);
    lastPoint = pt;
  });

  const endStroke = (e) => {
    if (!drawing) return;
    drawing = false;
    lastPoint = null;
    try {
      drawCanvas.releasePointerCapture(e.pointerId);
    } catch (_) {}
  };

  drawCanvas.addEventListener("pointerup", endStroke);
  drawCanvas.addEventListener("pointercancel", endStroke);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      closeMaskPainter();
    }
  });
}
