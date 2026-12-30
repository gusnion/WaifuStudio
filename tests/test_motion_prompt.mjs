import assert from "node:assert/strict";
import test from "node:test";
import { improveH3Prompt } from "../static/js/tabs/video_h3.js";

const elements = new Map();
function get(id) {
  if (!elements.has(id)) elements.set(id, { value: "", classList: { toggle() {} } });
  return elements.get(id);
}
globalThis.document = { getElementById: get };

function requestPrompt(t, mode = "i2v") {
  elements.clear();
  get("video-engine").value = "wan";
  get("video-mode").value = mode;
  get("video-prompt").value = "red coat";
  get("video-outfit-change").checked = true;
  get("video-motion-strength").value = "0";
  get("video-fixed-camera").checked = true;
  get("video-wan-cfg").value = "3";
  t.mock.method(globalThis, "setTimeout", () => 0);
  const fetch = t.mock.method(globalThis, "fetch", async () =>
    Response.json({ motion_positive: "A red coat appears." }));
  const pending = improveH3Prompt();
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.equal(path, "/api/motion");
  return { pending, body: JSON.parse(options.body) };
}

test("Wan I2V sends only motion controls to the assistant", async (t) => {
  const { pending, body } = requestPrompt(t);
  assert.deepEqual(body, {
    text: "red coat", rating: "nsfw", focus: "movimiento", strength: "balanceado",
    outfit_change: true, fixed_camera: true, motion_strength: 0,
  });
  await pending;
  assert.equal(get("video-prompt").value, "A red coat appears.");
});

test("First/last frame requests keep the original payload", async (t) => {
  const { pending, body } = requestPrompt(t, "flf2v");
  assert.deepEqual(body, {
    text: "red coat", rating: "nsfw", focus: "movimiento", strength: "balanceado",
  });
  await pending;
});

test("A late reply preserves manual edits", async (t) => {
  const { pending } = requestPrompt(t);
  get("video-prompt").value = "green jacket";
  await pending;
  assert.equal(get("video-prompt").value, "green jacket");
  assert.equal(get("btn-h3-prompt").disabled, false);
});

test("A late reply cannot reapply a disabled control", async (t) => {
  const { pending } = requestPrompt(t);
  get("video-outfit-change").checked = false;
  await pending;
  assert.equal(get("video-prompt").value, "red coat");
});
