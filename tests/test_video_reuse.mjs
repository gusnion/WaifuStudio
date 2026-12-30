import assert from "node:assert/strict";
import test from "node:test";
import { videoReuseParams } from "../static/js/tabs/video.js";

// La API H3 admite los modos antiguos. El selector de Wan admite I2V y FLF2V.
test("Wan recupera V2V como I2V sin perder el vídeo de referencia", () => {
  const reused = videoReuseParams({
    engine: "h3",
    mode: "v2v",
    profile: "rapido",
    variant: "turbo4",
    ref_video: "motion.mp4",
  });
  assert.equal(reused.mode, "i2v");
  assert.equal(reused.profile, "rapido");
  assert.equal(reused.variant, "turbo4");
  assert.equal(reused.ref_video, "motion.mp4", "ref_video debe preservarse");
});

test("Wan recupera Ref2VA como I2V y conserva las imágenes en su orden original", () => {
  const reused = videoReuseParams({
    mode: "ref2va",
    profile: "calidad",
    variant: "turbo8",
    ref_images: ["char_1.png", "char_2.png"],
  });
  assert.equal(reused.mode, "i2v");
  assert.equal(reused.profile, "calidad");
  assert.equal(reused.variant, "turbo8");
  assert.deepEqual(reused.ref_images, ["char_1.png", "char_2.png"], "ref_images debe preservarse");
});

test("El perfil Ref2VA y la variante VDN8 guardados por H3 se conservan", () => {
  const reused = videoReuseParams({
    engine: "h3", mode: "v2v", profile: "ref2va", variant: "vdn8", ref_video: "dance.mp4",
  });
  assert.equal(reused.mode, "i2v");
  assert.equal(reused.profile, "ref2va");
  assert.equal(reused.variant, "vdn8");
  assert.equal(reused.ref_video, "dance.mp4");
});

test("Wan conserva FLF2V e I2V y usa I2V si falta el modo o es desconocido", () => {
  assert.equal(videoReuseParams({ engine: "wan", mode: "i2v" }).mode, "i2v");
  const flf = videoReuseParams({ mode: "flf2v" });
  assert.equal(flf.mode, "flf2v", "flf2v debe mapear a flf2v");

  const fallback = videoReuseParams({ mode: "invalido" });
  assert.equal(fallback.mode, "i2v", "modo desconocido debe caer en i2v");

  const empty = videoReuseParams({});
  assert.equal(empty.mode, "i2v", "sin modo debe caer en i2v");
});

test("Wan manual conserva el movimiento y los parámetros del render guardado", () => {
  const saved = {
    mode: "flf2v", preset: "manual", wan_model: "nsfw_aio", wan_optimize: true,
    aspect: "horizontal", width: 896, height: 512, seconds: 3, seed: 0,
    steps: 12, shift: 5, sampler_name: "euler", scheduler: "simple",
    motion_negative: "camera shake",
  };
  const reused = videoReuseParams({ ...saved, engine: "wan", motion_positive: "Leaves drift." });
  for (const [field, value] of Object.entries(saved)) assert.equal(reused[field], value, field);
  assert.equal(reused.prompt, "Leaves drift.");
});

test("Personalizado restaura todos los controles explícitos", () => {
  const params = {
    mode: "i2v",
    profile: "personalizado",
    variant: "turbo8",
    encoder: "32b",
    lora_strength: 0.75,
    denoise: 0.8,
    sampler_name: "euler",
    scheduler: "karras",
    tile_size: 192,
    include_audio: false,
    sage: true,
    seconds: 10,
    width: 768,
    height: 1024,
    seed: 12345,
    prompt: "personaje anime corriendo",
  };
  const reused = videoReuseParams(params);
  assert.equal(reused.profile, "personalizado");
  assert.equal(reused.variant, "turbo8");
  assert.equal(reused.encoder, "32b", "encoder debe ser 32b");
  assert.equal(reused.lora_strength, 0.75, "lora_strength debe ser 0.75");
  assert.equal(reused.denoise, 0.8, "denoise debe ser 0.8");
  assert.equal(reused.sampler_name, "euler", "sampler_name debe ser euler");
  assert.equal(reused.scheduler, "karras", "scheduler debe ser karras");
  assert.equal(reused.tile_size, 192, "tile_size debe ser 192");
  assert.equal(reused.include_audio, false, "include_audio debe ser false");
  assert.equal(reused.sage, true, "sage debe ser true");
  assert.equal(reused.seconds, 10, "seconds debe ser 10");
  assert.equal(reused.width, 768, "width debe ser 768");
  assert.equal(reused.height, 1024, "height debe ser 1024");
  assert.equal(reused.seed, 12345, "seed debe ser 12345");
  assert.equal(reused.prompt, "personaje anime corriendo", "prompt debe preservarse");
});

test("Personalizado conserva los valores por defecto si faltan campos", () => {
  const reused = videoReuseParams({});
  assert.equal(reused.encoder, "4b", "encoder default es 4b");
  assert.equal(reused.lora_strength, 1.0, "lora_strength default es 1.0");
  assert.equal(reused.denoise, 1.0, "denoise default es 1.0");
  assert.equal(reused.sampler_name, "res_multistep", "sampler_name default es res_multistep");
  assert.equal(reused.scheduler, "simple", "scheduler default es simple");
  assert.equal(reused.tile_size, 256, "tile_size default es 256");
  assert.equal(reused.include_audio, true, "include_audio default es true");
  assert.equal(reused.sage, false, "sage default es false");
});
