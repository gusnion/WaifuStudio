import assert from "node:assert/strict";
import test from "node:test";
import { initHeader } from "../static/js/components/header.js";
import { setCurrentLang, translateText } from "../static/js/i18n-core.js";

function setup(t, respond, confirmed = true, lang = "en") {
  setCurrentLang(lang);
  const button = {
    dataset: {}, disabled: false,
    addEventListener(event, callback) {
      assert.equal(event, "click");
      assert.equal(this.click, undefined, "El evento solo se registra una vez");
      this.click = callback;
    },
  };
  const status = {
    dataset: {}, scrollIntoView() {},
    classList: { toggle(name, active) { status.error = name === "is-error" && active; } },
  };
  const elements = { "btn-shutdown": button, "shutdown-status": status };
  globalThis.document = {
    getElementById: id => elements[id],
    body: { appendChild(child) { this.notice = child; } },
  };
  globalThis.window = { confirm: t.mock.fn(() => confirmed) };
  const fetch = t.mock.method(globalThis, "fetch", respond);
  initHeader();
  initHeader();
  return { button, status, fetch };
}

test("El encabezado sin permiso de cierre no necesita los controles", () => {
  globalThis.document = { getElementById: () => null };
  initHeader();
});

test("Cancelar conserva los servicios locales y no envía la solicitud", async t => {
  const { button, fetch } = setup(t, () => {}, false, "es");
  await button.click();
  assert.equal(fetch.mock.callCount(), 0);
  assert.equal(button.disabled, false);
  assert.match(window.confirm.mock.calls[0].arguments[0], /Guarda tus cambios.*nube/);
});

test("Un clic doble envía un solo POST y deja el aviso fuera del menú", async t => {
  let resolve;
  const { button, status, fetch } = setup(t, () => new Promise(done => { resolve = done; }));
  assert.equal(translateText("Cerrar WaifuStudio"), "Shut down WaifuStudio");
  const pending = button.click();
  await button.click();
  assert.equal(status.textContent, "Requesting shutdown…");
  assert.equal(button.disabled, true);
  assert.match(window.confirm.mock.calls[0].arguments[0], /local engine and assistant.*Save.*Cloud services/);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.equal(url, "/api/shutdown");
  assert.equal(options.method, "POST");
  assert.equal(options.mode, "same-origin");
  assert.equal(options.redirect, "error");
  assert.equal(options.headers["X-Waifu-Action"], "shutdown");
  resolve(Response.json({ ok: true }, { status: 202 }));
  await pending;
  await button.click();
  assert.equal(window.confirm.mock.callCount(), 1);
  assert.equal(fetch.mock.callCount(), 1);
  assert.equal(document.body.notice, status);
  assert.match(status.textContent, /Shutdown accepted.*close this tab/);
  assert.equal(status.error, false);
  assert.equal(button.disabled, true);
});

for (const [reason, respond, message] of [
  ["servidor ocupado", () => new Response(null, { status: 409 }), /paused.*downloads/],
  ["acceso remoto", () => new Response(null, { status: 403 }), /local computer/],
  ["error del servidor", () => new Response(null, { status: 503 }), /confirm shutdown/],
  ["respuesta sin confirmación", () => Response.json({ ok: false }, { status: 202 }), /confirm shutdown/],
  ["código inesperado", () => Response.json({ ok: true }), /confirm shutdown/],
  ["pérdida de conexión", () => { throw new TypeError("Network error"); }, /confirm shutdown/],
]) {
  test("Sin reintentos automáticos en caso de " + reason, async t => {
    const { button, status, fetch } = setup(t, respond);
    await button.click();
    assert.equal(fetch.mock.callCount(), 1);
    assert.equal(button.disabled, false);
    assert.equal(document.body.notice, undefined);
    assert.match(status.textContent, message);
    assert.equal(status.error, true);
  });
}
