import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { setCurrentLang, translateText } from "../static/js/i18n-core.js";
import { initVideoTab, applyVideoEngine, generateVideo, reuseVideoGeneration, startNewVideo } from "../static/js/tabs/video.js";
import { initVideoH3 } from "../static/js/tabs/video_h3.js";
import { restoreWanMask, wanRenderControls } from "../static/js/components/wan_guidance.js";

const html = readFileSync(new URL("../templates/index.html", import.meta.url), "utf8");
const { presets } = JSON.parse(readFileSync(new URL("../registry/video_presets-v1.json", import.meta.url)));

function element() {
  return Object.assign(new EventTarget(), {
    value: "", style: {}, dataset: {}, options: [],
    classList: { add() {}, remove() {}, toggle() {} },
    querySelector() { return null; },
    removeAttribute() {},
    appendChild(child) { this.options.push(child); },
    replaceChildren() { this.options = []; this.value = ""; },
  });
}

function setup() {
  const elements = new Map();
  const get = id => {
    if (id === "video-jobs") return null;
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  };
  globalThis.document = { getElementById: get, createElement: element };
  globalThis.window = new EventTarget();
  for (const id of ["video-engine", "video-mode", "video-h3-aspect", "video-h3-seconds", "video-wan-preset"]) {
    const select = html.split(`<select id="${id}"`)[1].split("</select>")[0];
    const options = [...select.matchAll(/<option value="([^"]+)"([^>]*)>/g)];
    get(id).options = options.map(([, value]) => ({ value }));
    get(id).value = (options.find(match => match[2].includes("selected")) || options[0])[1];
  }
  get("video-wan-optimize").checked = /<input id="video-wan-optimize"[^>]* checked/.test(html);
  setCurrentLang("en");
  initVideoTab();
  initVideoH3();
  applyVideoEngine();
  function change(id, value, event = "change") {
    get(id).value = String(value);
    get(id).dispatchEvent(new Event(event));
  }
  return { get, change, summary: () => get("video-wan-size-info").textContent };
}

test("Wan conserva la duración elegida y muestra la resolución y los pasos reales", () => {
  const { get, change, summary } = setup();
  const seconds = get("video-h3-seconds");
  assert.equal(seconds.value, "8");
  assert.deepEqual(seconds.options.map(x => Number(x.value)), [1, 2, 3, 5, 8, 10, 12, 15]);
  assert.equal(get("video-wan-optimize").checked, true);
  assert.equal(translateText("Optimizar el uso de memoria de la GPU"), "Optimize for GPU memory");
  for (const preset of presets) {
    change("video-wan-preset", preset.id);
    for (const aspect of ["vertical", "horizontal"]) {
      change("video-h3-aspect", aspect);
      const { width, height } = preset[aspect];
      change("video-h3-seconds", 15);
      assert.equal(summary(), `15 s · 241 frames · 16 fps · ${width}×${height} · ${preset.steps} steps`);
    }
  }
  change("video-wan-preset", "manual");
  change("video-wan-resolution", "896x512");
  change("video-wan-steps", 9, "input");
  change("video-h3-seconds", 2);
  change("video-mode", "flf2v");
  assert.equal(summary(), "2 s · 33 frames · 16 fps · 896×512 · 9 steps");
  change("video-h3-aspect", "vertical");
  setCurrentLang("es");
  window.dispatchEvent(new Event("waifu:language-changed"));
  assert.equal(summary(), "2 s · 33 fotogramas · 16 fps · 512×896 · 9 pasos");
  change("video-engine", "h3");
  assert.deepEqual(seconds.options.map(x => Number(x.value)), [5, 8, 10, 12, 15]);
  assert.equal(get("video-wan-optimize-field").style.display, "none");
});

test("reutilizar un vídeo conserva su optimización y deja los antiguos sin cambios", async () => {
  const { get, summary } = setup();
  const optimize = get("video-wan-optimize");
  for (const [seconds, saved, expected] of [[1, {}, false], [2, { wan_optimize: true }, true], [3, { wan_optimize: false }, false]]) {
    await reuseVideoGeneration({ id: 1, params: { engine: "wan", preset: "rapido", seconds, ...saved } });
    assert.equal(optimize.checked, expected);
    assert.equal(summary(), `${seconds} s · ${16 * seconds + 1} frames · 16 fps · 432×768 · 4 steps`);
  }
  startNewVideo();
  assert.equal(optimize.checked, true);
  assert.equal(get("video-h3-seconds").value, "8");
});

test("el POST de Wan respeta el control y las opciones manuales", async t => {
  const { get, change } = setup();
  globalThis.FileReader = class {
    readAsDataURL() { this.result = "data:image/png;base64,AA=="; this.onload(); }
  };
  const requests = [];
  t.mock.method(globalThis, "fetch", async (path, opts) => {
    requests.push([path, opts.method, JSON.parse(opts.body)]);
    // Detener el envío antes de que se inicie el sondeo de la cola.
    return Response.json({ error: "fin de la simulación" }, { status: 400 });
  });
  get("video-image").files = [{}];
  get("video-prompt").value = "test";
  change("video-h3-seconds", 15);
  change("video-h3-aspect", "horizontal");
  change("video-wan-preset", "calidad");
  await generateVideo();
  const [path, method, quality] = requests[0];
  assert.equal(path, "/api/video/generate");
  assert.equal(method, "POST");
  assert.equal(quality.wan_optimize, true);
  assert.equal(quality.seconds, 15);
  assert.equal(quality.preset, "calidad");
  assert.ok(!("width" in quality || "height" in quality || "steps" in quality));
  assert.ok(!("wan_cfg" in quality || "motion_strength" in quality || "outfit_change" in quality));
  get("video-outfit-change").checked = true;
  change("video-motion-strength", 65, "input");
  get("video-wan-optimize").checked = false;
  change("video-mode", "flf2v");
  get("video-last-image").files = [{}];
  change("video-h3-seconds", 2);
  change("video-wan-preset", "manual");
  change("video-wan-resolution", "896x512");
  change("video-wan-steps", 13, "input");
  change("video-wan-cfg", 4.3, "input");
  await generateVideo();
  const manual = requests[1][2];
  assert.equal(manual.wan_optimize, false);
  assert.equal(manual.mode, "flf2v");
  assert.equal(manual.wan_cfg, 4.3);
  assert.ok(!("motion_strength" in manual || "outfit_change" in manual));
  assert.deepEqual([manual.seconds, manual.width, manual.height, manual.steps], [2, 896, 512, 13]);
});

test("Wan I2V restaura la guía, respeta cero y reinicia CFG con el perfil", async () => {
  const { get, change } = setup();
  const controls = {
    wan_cfg: 5.2, motion_strength: 0, outfit_change: true,
    preserve_pose: true, preserve_identity: true, fixed_camera: true,
  };
  await reuseVideoGeneration({ id: 2, params: { engine: "wan", preset: "manual", ...controls } });
  assert.deepEqual(wanRenderControls(), controls);
  assert.equal(get("video-cfg-value").textContent, "5.2");
  assert.equal(get("video-motion-value").textContent, "0%");
  change("video-wan-preset", "estandar");
  assert.equal(get("video-cfg-value").textContent, "4.0");
  assert.equal(wanRenderControls().wan_cfg, undefined);
  get("video-reset-motion").dispatchEvent(new Event("click"));
  assert.equal(wanRenderControls().motion_strength, undefined);
  startNewVideo();
  assert.equal(get("video-cfg-value").textContent, "1.0");
  assert.deepEqual(wanRenderControls(), {});
});

test("una máscara recuperada pertenece solo al primer archivo", async t => {
  const { get, change } = setup();
  const first = { name: "photo.png" };
  get("video-image").files = [first];
  globalThis.FileReader = class {
    readAsDataURL() { this.result = "data:image/png;base64,AAAA"; this.onload(); }
  };
  t.mock.method(globalThis, "fetch", async () => new Response("mock"));
  await restoreWanMask("test.png");
  assert.equal(wanRenderControls(first).motion_mask_b64, "data:image/png;base64,AAAA");
  assert.ok(!wanRenderControls({ name: "photo.png" }).motion_mask_b64);
  change("video-mode", "flf2v");
  assert.ok(!wanRenderControls(first).motion_mask_b64);
  change("video-mode", "i2v");
  get("video-clear-motion").dispatchEvent(new Event("click"));
  assert.ok(!wanRenderControls(first).motion_mask_b64);
});
