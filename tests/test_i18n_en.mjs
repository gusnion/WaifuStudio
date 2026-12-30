import assert from "node:assert/strict";
import { test } from "node:test";
import { translateText, translateAttribute } from "../static/js/i18n-core.js";
import { applyLanguage, initI18n } from "../static/js/i18n.js";

test("el inglés cubre pestañas, tutorial, vídeo y controles dinámicos", () => {
  assert.equal(translateText("Estudio", "en"), "Studio");
  assert.equal(translateText("1. Elige tu GPU", "en"), "1. Choose your GPU");
  assert.equal(translateText("Modelo de vídeo", "en"), "Video model");
  assert.equal(translateText("3 modelos instalados", "en"), "3 installed models");
  assert.equal(translateAttribute("Mas opciones", "en"), "More options");
  assert.equal(translateAttribute("Añadir a Personaje", "en"), "Add to Character");
  assert.equal(translateText("Dependencias (5)", "en"), "Dependencies (5)");
  assert.match(translateText("¿Quitar «style» del registro? El archivo .safetensors NO se borra.", "en"), /file will be kept/);
  assert.match(translateText("¿Borrar «style» del registro y ELIMINAR su archivo .safetensors? Esta acción no se puede deshacer.", "en"), /DELETE its .*cannot be undone/);
  assert.equal(translateText("Estudio", "es"), "Estudio");
  assert.equal(translateText("custom-model-01.gguf", "en"), "custom-model-01.gguf");
});

test("un idioma guardado tiene prioridad y los textos actualizados no se restauran obsoletos", () => {
  const store = new Map([["waifu_lang", "es"]]);
  const attrs = new Map([["placeholder", "Movimiento"], ["data-tip", "Mas opciones"]]);
  const field = {
    closest: () => null,
    getAttribute: (name) => attrs.get(name),
    hasAttribute: (name) => attrs.has(name),
    setAttribute: (name, value) => attrs.set(name, value),
  };
  const node = { nodeType: 3, nodeValue: " Estudio ", parentElement: field };
  globalThis.localStorage = {
    getItem: (key) => store.get(key),
    setItem: (key, value) => store.set(key, value),
  };
  globalThis.Node = { TEXT_NODE: 3 };
  globalThis.NodeFilter = { SHOW_TEXT: 4 };
  globalThis.window = new EventTarget();
  globalThis.document = {
    documentElement: {},
    getElementById: () => null,
    querySelectorAll: () => [],
    body: { querySelectorAll: (selector) => selector.includes("[placeholder]") ? [field] : [] },
    createTreeWalker: () => {
      const nodes = [node];
      return { currentNode: node, nextNode: () => nodes.pop() };
    },
  };

  initI18n();
  assert.equal(document.documentElement.lang, "es");
  applyLanguage("en");
  assert.equal(node.nodeValue, " Studio ");
  assert.equal(attrs.get("data-tip"), "More options");
  assert.equal(attrs.get("placeholder"), "Motion");
  node.nodeValue = "Galería";
  attrs.set("placeholder", "Modelo de vídeo");
  initI18n();
  assert.equal(document.documentElement.lang, "en");
  assert.equal(node.nodeValue, "Gallery");
  assert.equal(attrs.get("placeholder"), "Video model");
  applyLanguage("es");
  assert.equal(node.nodeValue, "Galería");
  assert.equal(attrs.get("placeholder"), "Modelo de vídeo");
});
