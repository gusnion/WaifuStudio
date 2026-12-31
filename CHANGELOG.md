# Changelog

## 3.2.6-hotfix — 2026-12-31

Hotfix quirúrgico de operación y estabilidad sobre la rama pública `3.2` (sin características experimentales ni cambios de flujo).

- `[FIX]` **Instalador limpio de Windows (`install.bat` + `install/install.ps1`)**: reemplazada la URL efímera diaria de FFmpeg BtbN (HTTP 404 al rotar builds) por release fija verificada con SHA-256 (`GyanD/codexffmpeg` `9.0.2`), corregido el fallo de coerción `List[string]` `+=` en PowerShell 5.1 ante avisos opcionales, escapados los paréntesis anidados en `install.bat` e incluido `install/` en `SAFE_CODE_DIRS` para actualizaciones `.ZIP`.
- `[FIX]` **Fluidez del servidor durante generación de prompts (`app/routes/prompt.py`)**: convertidos los endpoints síncronos de `llama-server` de `async def` a `def` en el threadpool de FastAPI para que mejorar prompts o generar movimiento nunca bloquee el event loop ni las lecturas de `/api/jobs`.
- `[FIX]` **Resiliencia de polling y protección anti-sobreescritura (`static/js/api.js`, `static/js/tabs/video_h3.js`, `app/engine.py`)**: distinción entre `TimeoutError` real y `AbortError` con tolerancia de hasta 3 timeouts de lectura consecutivos sin disparar falsos errores de motor, tope de 3 s al leer `/queue`, protección para que una respuesta tardía de `/api/motion` no sobrescriba ediciones manuales en `#video-prompt` y lectura real de motor/FPS.
- `[FIX]` **Cierre garantizado de `llama-server.exe` en Windows (`app/windows_job.py`, `app/llm_server.py`, `scripts/stop_engine.ps1`)**: vinculación del subproceso gestionado a un Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), limpieza garantizada en `finally` durante `stop()` y validación estricta de arrays/puerto en `stop_engine.ps1` para liberar siempre el puerto `8290` y la memoria al cerrar o ante fallos.
- `[FIX]` **Refresco de etiquetas dinámicas e i18n (`static/js/i18n.js`)**: actualización de textos fuente cacheados cuando los controles modifican dinámicamente nodos de texto o atributos `data-tip`, más traducción de diálogos `confirm()` pendientes.

## 3.2.5 — 2026-12-19

Versión de cierre de estabilización y seguridad de la rama pública `3.2` (auditoría QA + chaos testing).

- `[SECURITY]` Endurecimiento de seguridad en descargas y actualizador: saneamiento con `shlex.quote` + allowlist de subcarpetas/extensiones en Model Hub (local y GCP), verificación estricta de hostname HTTPS antes de enviar tokens (`HF_TOKEN`/`CIVITAI_API_KEY`), restricción del actualizador remoto al repo oficial y límites de streaming/anti zip-bomb en `POST /api/update/apply_zip`.
- `[FIX]` **Editor + Inpaint**: conectado `mask_b64` de punta a punta en el backend de Editor (`app/routes/editor.py` + `app/editor.py`) y preservación de canal alfa/luminancia al redimensionar máscaras en Imagen.
- `[FIX]` **Model Hub y Dependencias**: corregidos los filtros por ámbito de HuggingFace (sin operador `OR`), unificado `RealESRGAN_x2.pth` con Upscaler, pack `Wan 2.1/2.2 VAE` con tamaño y nombre reales, detección de archivos truncados de 0 bytes, auto-dependencias Anima por metadatos `modelspec` + categoría `Dependencias` y borrado seguro en raíz `models/`.
- `[FIX]` **Estabilidad de API y UI**: eliminados HTTP 500 ante payloads JSON inválidos, validación previa de parámetros/imágenes sin dejar archivos huérfanos en `ComfyUI/input/`, protección anti doble clic en botones críticos, cierre con `Escape` en `Model Hub` y `Motor GPU`, recarga correcta en `Audio`/`OC Maker`/`Addons`, contraste accesible en botones deshabilitados (tema claro/oscuro), `timeout` en FFmpeg de Audio y traducciones/humanización del banner de primer arranque.

## 3.2.0 — 2026-12-18

Versión base consolidada multiplataforma (Windows + Linux + macOS) con mejoras de calidad de vida, administración completa de modelos y herramientas creativas.

- `[HUB]` Nueva pestaña **Instalados** en el Model Hub categorizada automáticamente en **Imagen**, **Editores**, **Vídeo**, **Asistente LLM** y **Otros** (con peso en GB y borrado seguro). Añadidas alternativas de **Editores** (`Qwen-Image 2.1 FP8` / `Turbo GGUF`) y filtro por ámbito (**Imagen**, **Editores**, **Vídeo Wan / MiniMax H3**) en HuggingFace.
- `[INPAINT]` **Pincel Interactivo de Máscara** (`<canvas>` HTML5 nativo con pincel, goma, tamaño y deshacer) para Inpaint en **Imagen** (`LoadImageMask` + `SetLatentNoiseMask`) y máscara sobre la 1ª referencia en **Editor**.
- `[PREVIEW]` **Preview visual latente en vivo** durante el muestreo (`app/progress.py` → `GET /api/jobs/{id}/preview`) y lectura automática de metadatos **`ModelSpec`** embebidos en `.safetensors`.
- `[ENGINE]` Arranque y apagado bajo demanda del motor local desde **Motor GPU → Mi PC** (`POST /api/cloud/local/start|stop`, auto-arranque al generar, sin cargar ComfyUI en `start.bat` cuando se usa nube).
- `[INSTALL]` Instaladores limpios sin descarga automática de 120 GB de modelos en los 3 SO (`install.bat`, `install.sh --with-engine`), icono nativo **`WaifuStudio.app`** en macOS, **Tour Guiado Interactivo (Spotlight)** en el primer arranque y **Actualizador ZIP + Git** con drag & drop desde el menú `☰`.

## 3.0.0 — 2026-12-16

Lanzamiento mayor multiplataforma (Linux + Windows) con soporte de **Mi Nube Privada** y **Model Hub estilo LM Studio**.

- `[LINUX]` Instalador unificado `install.sh` (uv + `.venv-linux` + servicio `systemd --user` + acceso directo `.desktop`), lanzadores `start.sh`/`stop.sh`/`healthcheck.sh`/`open_webapp.sh`/`update.sh`, `static/manifest.webmanifest` y guía `docs/linux.md`. Compatibilidad total con Windows (`install.bat`) preservada.
- `[CLOUD]` Motor `ComfyEngine` agnóstico en modo remoto (`POST /upload/image`, `GET /view`, `GET /object_info`, `reconfigure` en caliente). Conectores para **Google Cloud (Compute Engine NVIDIA L4 24 GB con túnel SSH, auto-zona y auto-apagado por inactividad)**, **RunPod (API REST/GraphQL)** y **Vast.ai / URL Remota**.
- `[UX]` Wizard inicial *"¿En mi PC (Local) o En mi propia Nube (Privado)?"*, modal de control GPU y botón de apagado rápido (`$0/h`) en la barra superior.
- `[HUB]` **Model Hub** integrado (HuggingFace + Civitai) con semáforo de compatibilidad de VRAM (`Compatible` / `Offload` / `Usar GPU Nube`), gestión local de tokens e instalación en 1 clic a Local o directo en la VM nube.
- `[PACKS]` Reconversión de `Addons` a **Packs Curados & Addons** (`/api/packs/*` para importar `.zip` con `pack.json` de estilos, poses, outfits y prompts de vídeo).
- `[VIDEO]` Variante `cloud_fp8_turbo4` de **MiniMax H3** (`Comfy-Org/MiniMax-H3` + `lightx2v/Minimax-h3-Turbo` 4-step `v1.3`) para GPUs de 24 GB.

## 2.5.1 — 2026-10-30

Primer y único tag de la línea 2.5. Cubre las funciones congeladas de 2.5 y las correcciones de 2.5.1.

- `[OC]` OC Maker rediseñado: modal Crear/Generar, catálogo completo y tags manuales, autosave, referencias local/galería paginada, multivistas 4/6/8, duplicar/renombrar/eliminar con confirmación.
- `[COMPAT]` Registro de capacidades y motores de vídeo; validación por registro y endpoint de lectura.
- `[REGISTRY]` Contrato de propiedad/estado de pesos por addon y ruta efectiva del directorio de modelos.
- `[MODEL]` Vídeo Wan AIO adopta el text encoder NSFW fp8 y el LoRA `NSFW-22-H-e8` a 0.8; comparación previa de 4 variantes sin adopción del resto.
- `[UI]` AUDIO en tres pasos; OC Maker como pestaña real; fichas flotantes de modelo, LoRA y prompts.
- `[FIX]` Correcciones de Estudio, audio a demanda, vídeo local por tramos y textos de referencia.
- `[DOCS]` `SKILL.md` descargable y ampliado; guía de conexión de agentes; README reescrito.
- `[SEC]` Guard de pre-push y checklist de limpieza.

## 2.5.0 — 2026-10-28 (funciones congeladas, sin tag)

- Cierre manual de 2.5: 42 ítems `[x]` + C-42 `[!]` autorizado por el usuario.
- Sin tag `v2.5.0` ni release remoto: el remoto rechazó la clave pública y `gh release view v2.5.0` dio `release not found`.
- Instalación limpia verificada en `G:\IA\WAIFU-25-clean`: app, ComfyUI 0.42.5, `app.health` OK y primera imagen gen 1.
- Suite final: 1.785 tests OK, 1 skipped.
- Evidencia y auditoría: `docs/2.5/CIERRE_2.5.md`.

## Unreleased — Video Wan 2.2 sin BETA

- Video queda sin badge BETA y sin controles visibles H3/VDN.
- Prompt enhancer Wan con enfoque (movimiento/cámara/acción/expresión) y fuerza.
- Guía Wan integrada con plantillas de retrato, caminata y acción.
- Preview de imagen inicial/final, prompt negativo, sampling manual y seed.
- Perfiles Fast/Standard/Quality y modo Manual con sampler, scheduler, pasos, shift y resolución propia.
- Envío directo de un vídeo generado a Timeline.
- Timeline migrado de H3 a Wan para Continuar I2V y Puente FLF2V.
- **Wan 2.2 NSFW AIO v10 Q4_K_M** opcional: grafo de un solo UNet y un `KSampler`; selector “Wan 2.2 NSFW AIO v10 · experimental”; solo I2V. Verificado con clip de 5 s a 432×768 en RTX 3060.
- MMAudio conserva su motor actual; se aplican los prompts de TW-12: positivo `soft breathing, quiet moans, wet sounds, fabric rustling` y negativo `speech, talking, dialogue, shouting, screaming, singing, crowd`.
- No se añadió pestaña de Audio ni modelos de sonido nuevos.
- Suite offline: 1.731 tests OK, 1 skipped.

## 2.1.0 — 2026-10-26

### Motor y modelos

- ComfyUI 0.42.5 como base.
- Wan 2.2 I2V/FLF2V con high/low Q4_K_S, umt5 Q5_K_M, VAE Wan 2.1 y LightX2V.
- Perfiles Fast (4 pasos/CFG 1) y Quality (30 pasos/CFG 4, LoRA 0).
- Audio MMAudio en los MP4 de Wan.
- Set oficial: Animagine XL 4.0 Opt, RealVisXL V5 y Juggernaut XL Ragnarok.
- FFmpeg/FFprobe con URL, tamaño y SHA256 fijados.

### Producto

- Editor Qwen-Image 2.1 con licencia persistida y multivista 4/6/8.
- Defaults por modelo editables desde la UI.
- Addons: ZIP, slots exclusivos, rollback y catálogo externo con `requires_core`.
- Timeline: el primer clip fija ancho, alto y FPS.
- Tokens de diseño, tema claro/oscuro AA y sistema visual en pestañas canónicas.
- Chequeo de primera ejecución con reintentos y detección de la GPU de mayor VRAM.
- Catálogo web JSON descargable.
- Guías de agente y SKILL de API.

### Correcciones

- El motor selecciona la GPU de mayor VRAM mediante `CUDA_VISIBLE_DEVICES`.
- El aviso de primera ejecución reintenta antes de mostrar un falso positivo.
- La multivista usa una sola referencia por vista y pausa entre jobs para no saturar 12 GB.

### Verificación

- Suite offline: 1.643 tests OK, 1 skipped.
- Tests JS de Timeline, cola, audio, upscaler, reúso de vídeo y multivista.
