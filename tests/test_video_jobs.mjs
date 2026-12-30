import assert from "node:assert/strict";
import { test } from "node:test";
import { initVideoJobs } from "../static/js/tabs/video_jobs.js";
import { setCurrentLang } from "../static/js/i18n-core.js";
import { state } from "../static/js/state.js";
import { enqueueJobs } from "../static/js/api.js";

function element() {
  return {
    children: [], dataset: {},
    append(...children) { this.children.push(...children); },
    insertBefore(child, before) {
      child.remove?.();
      this.children.splice(before ? this.children.indexOf(before) : this.children.length, 0, child);
      child.remove = () => this.children.splice(this.children.indexOf(child), 1);
    },
    addEventListener(name, fn) { this[name] = fn; },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
  };
}

function setup(t, fetch) {
  const elements = new Map();
  function get(id) {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  }
  const timers = new Set();
  t.mock.method(globalThis, "setTimeout", (fn, ms) => {
    const timer = { fn, ms };
    timers.add(timer);
    return timer;
  });
  t.mock.method(globalThis, "clearTimeout", timer => timers.delete(timer));
  t.mock.method(globalThis, "fetch", fetch);
  globalThis.document = { ...element(), getElementById: get, createElement: element };
  globalThis.window = new EventTarget();
  const video = get("panel-video");
  video.classList = { contains: () => video.active };
  state.videoViewer.items = [];
  state.activeJobId = "otra-pestaña";
  setCurrentLang("en");
  const updates = [];
  const refresh = initVideoJobs(jobs => updates.push(jobs));
  const rows = get("video-jobs-list").children;
  async function tick(ms = 2000) {
    assert.equal(timers.size, 1);
    const [timer] = timers;
    assert.equal(timer.ms, ms);
    timers.delete(timer);
    await timer.fn();
  }
  return { refresh, rows, updates, timers, tick, video, get };
}

test("una pausa conserva el callback y no bloquea los trabajos siguientes", async t => {
  const completed = [];
  const statuses = [
    ["first", "paused", false], ["second", "pausing", true], ["second", "paused", true],
    ["second", "done", false], ["first", "done", false],
  ];
  const { timers } = setup(t, async path => {
    const [id, status, is_active] = statuses.shift();
    assert.equal(path, "/api/jobs/" + id);
    return Response.json({ status, is_active, id });
  });
  await enqueueJobs(["first", "second"], {
    manageCancel: false, statusFn() {}, progressFn() {},
    onDone: job => completed.push(job.id),
  });
  for (let i = 0; i < 5; i++) {
    const [timer] = timers;
    assert.equal(timer.ms, 1000);
    timers.delete(timer);
    timer.fn();
    await new Promise(resolve => setImmediate(resolve));
    if (i < 3) assert.deepEqual(completed, []);
  }
  assert.deepEqual(completed, ["second", "first"]);
  assert.equal(state.activeJobsCount, 0);
  assert.equal(timers.size, 0);
});

test("los controles siguen al ID del servidor y reflejan la pausa real", async t => {
  const queued = { job_id: "next", gen_id: 21, kind: "video", status: "queued", can_pause: true };
  const active = {
    job_id: "live/1", gen_id: 20, kind: "video", status: "running",
    can_pause: true, is_active: true, progress: {},
  };
  const image = { job_id: "image", gen_id: 19, kind: "image", status: "queued" };
  const posts = [];
  let items = [queued, image, active];
  const { refresh, rows, tick, video, timers, get } = setup(t, async (path, options) => {
    if (options.method === "POST") {
      posts.push(path);
      if (path.endsWith("/pause")) {
        Object.assign(active, { status: "pausing", can_pause: false, can_resume: true });
      } else {
        Object.assign(active, { status: "running", can_pause: true, can_resume: false });
      }
      return Response.json({ status: active.status });
    }
    assert.equal(path, "/api/jobs");
    return Response.json({ items });
  });
  await refresh();
  assert.equal(globalThis.fetch.mock.callCount(), 0);
  video.active = true;
  await refresh();
  assert.equal(rows.length, 2);
  const [info, toggle, , bar] = rows[0].children;
  assert.equal(info.children[0].textContent, "#20 · Generating");
  assert.equal(info.children[1].textContent, "Preparing video…");
  assert.equal(bar.value, undefined);
  assert.equal(toggle["aria-label"], "Pause #20");
  active.progress = { step: 2, total: 5, percent: 40, block: 7, blocks: 40, passes: 3, node: 6 };
  await tick();
  assert.equal(rows[0].children[1], toggle);
  assert.equal(bar.value, 40);
  assert.match(info.children[1].textContent, /step 2\/5 · Pass 3 · Block 7\/40 · 40% · Node 6/);
  await toggle.click();
  assert.equal(info.children[0].textContent, "#20 · Pausing...");
  active.status = "paused";
  Object.assign(queued, { status: "paused", can_resume: true, can_pause: false });
  await tick();
  assert.equal(toggle.textContent, "Resume");
  assert.match(info.children[1].textContent, /GPU reserved/);
  assert.equal(rows[1].children[0].children[1].textContent, "On hold");
  setCurrentLang("es");
  window.dispatchEvent(new Event("waifu:language-changed"));
  assert.equal(toggle.textContent, "Reanudar");
  await toggle.click();
  assert.deepEqual(posts, ["/api/jobs/live%2F1/pause", "/api/jobs/live%2F1/resume"]);
  document.hidden = true;
  await tick();
  assert.equal(timers.size, 0);
  items = [image];
  document.hidden = false;
  await document.visibilitychange();
  assert.equal(get("video-jobs").hidden, true);
  assert.equal(timers.size, 0);
});

test("el reloj depende del tiempo activo del motor, sin sumar la cola ni la pausa", async t => {
  const job = {
    job_id: "later", gen_id: 10, kind: "video", status: "queued", is_active: false,
    created_at: new Date(Date.now() - 7200000).toISOString(), elapsed_seconds: null, progress: {},
  };
  const { refresh, rows, video, tick } = setup(t, async () => Response.json({ items: [job] }));
  video.active = true;
  await refresh();
  const detail = () => rows[0].children[0].children[1].textContent;
  assert.doesNotMatch(detail(), /Generation time|120:|Since submission/);
  Object.assign(job, { status: "running", is_active: true });
  await tick();
  assert.equal(detail(), "Preparing video…");
  job.elapsed_seconds = 0;
  await tick();
  assert.match(detail(), /Generation time 0:00/);
  Object.assign(job, { status: "paused", elapsed_seconds: 540, progress: { step: 6, total: 12 } });
  await tick();
  assert.match(detail(), /50% · Generation time 9:00/);
  await refresh();
  assert.match(detail(), /Generation time 9:00/);
  job.status = "running";
  job.elapsed_seconds = 543;
  await tick();
  assert.match(detail(), /Generation time 9:03/);
  setCurrentLang("es");
  window.dispatchEvent(new Event("waifu:language-changed"));
  assert.match(detail(), /Tiempo de generación 9:03/);
});

test("servidor anterior: cancelar solo vídeos, sin reactivar cancelados", async t => {
  const calls = [];
  const { refresh, rows, video, tick } = setup(t, async (path, options) => {
    calls.push(path);
    if (path === "/api/jobs") return Response.json({ items: [
      { job_id: "first", gen_id: 1, status: "running" },
      { job_id: "hold", gen_id: 2, status: "queued" },
      { job_id: "image", gen_id: 3, status: "queued" },
      { job_id: "gone", gen_id: 4, status: "queued" },
    ] });
    if (path === "/api/gallery/2") return Response.json({ kind: "video", status: "queued" });
    if (path === "/api/gallery/3") return Response.json({ kind: "image" });
    if (path === "/api/gallery/4") return Response.json({ kind: "video", status: "cancelled" });
    if (path === "/api/jobs/first") return Response.json({ status: "running", progress: { percent: 17 } });
    assert.equal(path, "/api/jobs/hold/cancel");
    assert.equal(options.method, "POST");
    return Response.json({ status: "cancelled" });
  });
  video.active = true;
  state.videoViewer.items = [
    { id: 1, kind: "video", params: { steps: 30 }, created_at: new Date(Date.now() - 65000).toISOString() },
  ];
  await refresh();
  assert.equal(rows.length, 2);
  assert.equal(rows[0].children[3].value, 17);
  assert.doesNotMatch(rows[0].children[0].children[1].textContent, /Since submission|Generation time/);
  assert.equal(rows[1].children[1].hidden, true);
  await rows[1].children[2].click();
  await tick();
  assert.equal(rows.length, 1);
  assert.equal(rows[0].children[0].children[0].textContent, "#1 · Generating");
  assert.deepEqual(calls.filter(path => path.startsWith("/api/gallery/")),
    ["/api/gallery/2", "/api/gallery/3", "/api/gallery/4"]);
  assert.ok(calls.includes("/api/jobs/hold/cancel"));
});

test("una respuesta tardía no restaura trabajos terminados", async t => {
  let release;
  const { video, refresh, rows, timers } = setup(t, () => new Promise(resolve => { release = resolve; }));
  video.active = true;
  const stale = refresh();
  const old = release;
  const current = refresh();
  assert.equal(fetch.mock.calls[0].arguments[1].signal.aborted, true);
  release(Response.json({ items: [] }));
  await current;
  old(Response.json({ items: [{ job_id: "stale", gen_id: 1, kind: "video", status: "queued" }] }));
  await stale;
  assert.equal(rows.length, 0);
  assert.equal(timers.size, 0);
});

test("una espera agotada conserva la última lectura y se recupera en el siguiente sondeo", async t => {
  let time = "12:00:00";
  t.mock.method(Date.prototype, "toLocaleTimeString", () => time);
  const job = { job_id: "one", gen_id: 1, kind: "video", status: "running", progress: { percent: 33 } };
  let blocked = false;
  const { refresh, rows, video, tick, get, updates } = setup(t, async (_, { signal }) => {
    if (blocked) return new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason));
    });
    return Response.json({ items: [job] });
  });
  video.active = true;
  await refresh();
  const row = rows[0];
  const checked = get("video-jobs-checked");
  const error = get("video-jobs-error");
  time = "12:00:17";
  blocked = true;
  const waiting = tick();
  await tick(15000);
  await waiting;
  assert.equal(updates.length, 1);
  assert.equal(rows[0], row);
  assert.equal(row.children[3].value, 33);
  assert.equal(checked.textContent, "Last checked 12:00:00");
  assert.equal(error.textContent, "Queue update timed out. Retrying…");
  setCurrentLang("es");
  window.dispatchEvent(new Event("waifu:language-changed"));
  assert.match(error.textContent, /tiempo de espera.*Reintentando/);
  assert.equal(checked.textContent, "Última consulta 12:00:00");
  blocked = false;
  job.progress.percent = 60;
  await tick();
  assert.equal(row.children[3].value, 60);
  assert.equal(error.hidden, true);
  assert.equal(checked.textContent, "Última consulta 12:00:17");
});

test("un fallo parcial de la API antigua conserva solo los vídeos aún en cola", async t => {
  let failed = false;
  const items = [
    { job_id: "one", gen_id: 1, status: "running" },
    { job_id: "two", gen_id: 2, status: "queued" },
  ];
  const { refresh, rows, video, tick, get } = setup(t, async path => {
    if (path === "/api/jobs") return Response.json({ items });
    if (failed) throw new TypeError("connection lost");
    return Response.json({ status: "running", progress: { percent: 40 } });
  });
  state.videoViewer.items = [{ id: 1, kind: "video" }, { id: 2, kind: "video" }];
  video.active = true;
  await refresh();
  const first = rows[0];
  items.pop();
  failed = true;
  await tick();
  assert.equal(rows.length, 1);
  assert.equal(rows[0], first);
  assert.equal(first.children[3].value, 40);
  assert.equal(get("video-jobs-error").textContent, "Could not refresh the queue. Retrying…");
  items.pop();
  await tick();
  assert.equal(get("video-jobs").hidden, true);
});

test("ocultar la ventana cancela las consultas y no reenvía las acciones", async t => {
  let posts = 0;
  const { refresh, video, rows, timers, get } = setup(t, async (_, { method, signal }) => {
    if (method === "POST") {
      posts++;
      return Response.json({ error: "No disponible" }, { status: 409 });
    }
    if (posts) return new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason));
    });
    return Response.json({ items: [{ job_id: "one", gen_id: 1, status: "queued", kind: "video" }] });
  });
  video.active = true;
  await refresh();
  const action = rows[0].children[2].click();
  await new Promise(resolve => setImmediate(resolve));
  document.hidden = true;
  await document.visibilitychange();
  await action;
  assert.equal(posts, 1);
  assert.equal(timers.size, 0);
  assert.equal(get("video-jobs-error").textContent, "#1 · No disponible");
});
