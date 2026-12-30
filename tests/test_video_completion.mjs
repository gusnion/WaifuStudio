// Otra ventana ejecuta el trabajo. Aquí no se recibe ningún evento de la cola.
import assert from "node:assert/strict";
import { state } from "../static/js/state.js";
import { generateVideo, loadVideoViewer } from "../static/js/tabs/video.js";
import { loadGalleryTab } from "../static/js/tabs/gallery.js";
import { setCurrentLang } from "../static/js/i18n-core.js";

function element(id) {
  const classes = new Set();
  return {
    id, children: [], clientWidth: 420, value: "", style: {},
    classList: {
      contains: (name) => classes.has(name),
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
      toggle: (name, enabled) => enabled ? classes.add(name) : classes.delete(name),
    },
    appendChild(child) { this.children.push(child); },
    replaceChildren() { this.children = []; },
    setAttribute(key, value) { this[key] = value; },
    getAttribute(key) { return this[key]; },
    removeAttribute(key) { delete this[key]; },
    addEventListener() {}, pause() {}, load() {},
  };
}

const elements = new Map();
function get(id) {
  if (!elements.has(id)) elements.set(id, element(id));
  return elements.get(id);
}
globalThis.document = {
  getElementById: get, createElement: element, addEventListener() {},
  visibilityState: "visible", hidden: false,
};
globalThis.window = new EventTarget();
const { switchTab } = await import("../static/js/main.js");

// Las peticiones ya resueltas deben haber cancelado su propio temporizador.
const timers = new Set();
globalThis.setTimeout = (fn, ms) => {
  const timer = { fn, ms };
  timers.add(timer);
  return timer;
};
globalThis.clearTimeout = (timer) => timers.delete(timer);
const settle = () => new Promise((resolve) => setImmediate(resolve));
async function tick(ms = 2000) {
  const matching = [...timers].filter((timer) => timer.ms === ms);
  assert.equal(matching.length, 1, "Debe quedar un único temporizador por intervalo");
  const [timer] = matching;
  timers.delete(timer);
  timer.fn();
  await settle();
}

const url = "/media/8/result.mp4";
for (const [tab, view, load, container] of [
  ["video", state.videoViewer, () => loadVideoViewer(), "video-thumbs"],
  ["gallery", state.galleryTab, () => loadGalleryTab(state.galleryTab.page), "gallery-grid"],
]) {
  const requests = [];
  let status = "queued";
  let fail = false;
  let delay = false;
  let release;
  globalThis.fetch = async (path) => {
    requests.push(path);
    if (fail) throw new Error("Corte de red");
    const items = [
      { id: 9, kind: "video", status: "done", urls: ["/media/9/other.mp4"] },
      { id: 8, kind: "video", status, urls: status === "done" ? [url] : [] },
    ];
    if (delay) await new Promise((resolve) => { release = resolve; });
    return { ok: true, json: async () => ({ count: 30, items }) };
  };

  view.page = 2;
  if (tab === "video") view.selectedId = 8;
  else Object.assign(view, { kind: "video", q: "demo" });
  switchTab(tab);
  await settle();
  assert.equal(view.items[1].status, "queued");
  assert.match(requests[0], /^\/api\/gallery\?.*offset=[1-9]/);
  document.hidden = true;
  await tick();
  assert.equal(requests.length, 1);
  document.hidden = false;
  status = "running";
  await tick();
  assert.equal(view.items[1].status, "running");
  const firstCard = get(container).children[0];
  await tick();
  assert.equal(get(container).children[0], firstCard, "Sin cambios, conservar las miniaturas");
  fail = true;
  await tick();
  fail = false;
  status = "done";
  await tick();
  assert.equal(view.items[1].status, "done");
  assert.equal(view.page, 2);
  assert.equal(timers.size, 0);
  if (tab === "video") {
    assert.equal(view.selectedId, 8);
    assert.equal(get("video-preview").src, url);
  } else {
    assert.equal(get(container).children[1].children[0].children[0].src, url);
  }

  // Una respuesta anterior no puede volver a mostrar el trabajo en curso.
  status = "running";
  delay = true;
  const stale = load();
  delay = false;
  status = "done";
  await load();
  release();
  await stale;
  assert.equal(view.items[1].status, "done");
  assert.equal(timers.size, 0);

  status = "queued";
  await load();
  switchTab("guide");
  const before = requests.length;
  if (timers.size) await tick();
  assert.equal(requests.length, before, "No consultar una pestaña inactiva");
  status = "cancelled";
  switchTab(tab);
  await settle();
  assert.equal(view.items[1].status, "cancelled");
  assert.equal(view.page, 2);
  assert.ok(requests.every((path) => path === requests[0]), "Conservar página y filtros");
  assert.equal(timers.size, 0);
  console.log(tab, "actualización de vídeos verificada");
}

// En la ventana de origen no saltar a un vídeo posterior aún en cola.
setCurrentLang("en");
globalThis.FileReader = class {
  readAsDataURL() { this.result = "data:image/png;base64,AA=="; this.onload(); }
};
let jobStatus = "running";
globalThis.fetch = async (path) => {
  if (path === "/api/video/generate") return Response.json({ job_id: "test" });
  if (path === "/api/jobs/test") {
    return Response.json({ status: jobStatus, gen_id: 8, progress: { percent: 75 } });
  }
  assert.match(path, /^\/api\/gallery\?/);
  return Response.json({ count: 2, items: [
    { id: 9, kind: "video", status: "queued", urls: [] },
    { id: 8, kind: "video", status: jobStatus, urls: jobStatus === "done" ? [url] : [] },
  ] });
};
switchTab("video");
get("video-image").files = [{}];
get("video-prompt").value = "test";
await generateVideo();
await settle();
await tick(1000);
assert.match(get("video-status").textContent, /Generating/i);
assert.equal(get("video-progress-fill").style.width, "75%");
state.videoViewer.selectedId = 8;
jobStatus = "done";
await tick(1000);
assert.equal(get("video-status").textContent, "Ready");
assert.ok(get("video-progress").classList.contains("hidden"));
assert.equal(state.videoViewer.selectedId, 8);
assert.equal(get("video-preview").src, url);
assert.equal(get("btn-video-to-timeline").disabled, false);
console.log("Finalización local sin perder el vídeo seleccionado verificada");
