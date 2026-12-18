# Ideas de Sesión — WaifuStudio (Borrador para revisión futura)

Archivo de notas acumulativas de ideas surgidas en conversación. Incluye evaluación preliminar para retomarlas o descartarlas más adelante.

---

## Idea 1: Compatibilidad de WaifuStudio con macOS `[COMPLETADA]`
- **Planteamiento:** Hacer viable WaifuStudio en macOS (actualmente soporta Windows y Linux).
- **Viabilidad:**
  - **Modo Webapp local + Runpod (Cloud GPU):** **Muy viable.** El runtime de la webapp (`requirements.txt`: FastAPI, Uvicorn, Jinja2, aiohttp, Pillow) es Python puro. `start.sh` ya funciona en bash. Solo requiere adaptar `install.sh` para detectar `Darwin` (omitir `systemd --user` y `.desktop`, usar `brew install ffmpeg`, y usar binario macOS de `llama-server` si se usa LLM/Visión local).
  - **Modo Engine local (Apple Silicon MPS sin Runpod):** **Limitado / no recomendado para todo el stack.** `install/install.ps1` y `manifest.nodes.json` dependen de CUDA 13.0 (`cu130`), `triton_windows` y `sageattention`, que no existen en macOS. Vídeo (Wan 2.2), Editor (Qwen-Image 2.1) y Kohya LoRA tendrían fuertes limitaciones o fallos en MPS.
- **Estado:** **COMPLETADA** (modo Webapp local + GPU Nube). `install.sh` detecta `Darwin`, crea `.venv-macos` y `~/Applications/WaifuStudio.app`; `start.sh`, `update.sh`, `start_engine.sh` y `open_webapp.sh` ya soportan macOS; documentado en `docs/macos.md`. *(El modo engine local MPS queda descartado para todo el stack por dependencias CUDA).*

---

## Idea 2: Pestaña con consola integrada para correr agentes CLI (`opencode`, `agy.exe`, etc.) dentro de WaifuStudio `[PENDIENTE / WSEA]`
- **Planteamiento:** Añadir una pestaña con terminal dentro de la UI de WaifuStudio para lanzar agentes de terminal (`opencode`, `agy.exe`, etc.) ya ubicados en el directorio de `WAIFU` y con acceso a `SKILL.md` / API HTTP (`http://127.0.0.1:8765`) para generar imágenes, vídeos, etc. directamente.
- **Viabilidad técnica:** **Viable.**
  - Frontend: `xterm.js` (Vanilla JS, sin bundler necesario usando ES module / build estático).
  - Backend: WebSocket en FastAPI conectado a un PTY (`pty` stdlib en Linux/macOS; `pywinpty` / ConPTY en Windows) con `cwd` en la raíz de `WAIFU`.
  - **Requisito de seguridad crítico:** Solo habilitar la terminal si `WAIFU_APP_HOST` es `127.0.0.1` / `localhost` (nunca exponer un PTY sin auth en LAN/red).
  - **Complejidad extra:** Mantenimiento de `pywinpty` en Windows, manejo de resize y limpieza de procesos hijos al cerrar la app.
- **Comodidad (UX):**
  - **A favor:** Todo en una sola ventana; baja la barrera para usuarios que no usan terminal; el agente ya arranca en el directorio correcto.
  - **En contra:** Los TUI en navegador tienen fricciones de atajos (`Ctrl+W`, `Ctrl+C`/`V`, scroll/mouse tracking) frente a una terminal nativa, y el uso externo desde el harness propio ya funciona igual mediante `SKILL.md`.
- **Legalidad / Términos de uso (ToS):**
  - **Válido en uso local PTY:** Si la pestaña solo abre una terminal local donde el usuario ejecuta el binario oficial que ya tiene instalado con su propia cuenta/suscripción, actúa igual que Windows Terminal / iTerm2.
  - **Límites a evitar:**
    1. No redistribuir binarios propietarios de terceros dentro de WaifuStudio.
    2. No exponerlo como servicio multiusuario compartiendo una suscripción personal.
    3. No extraer tokens OAuth de suscripciones de consumidor para consumirlos fuera del CLI oficial (prohibido por varios proveedores).
    4. Verificar ToS específicos de cada cliente (p. ej. `agy.exe`) si se piensa documentar o automatizar.
- **Estado:** Idea anotada para evaluar si aporta suficiente valor frente a usar el agente en terminal externa.

---

## Idea 2b: Mitigación de fricciones de consola en navegador y referentes Open Source
- **¿Es abordable lo de "en contra"?** Sí:
  - Render TUI fiel con `xterm.js` + `@xterm/addon-webgl` (fallback canvas) + `fit`.
  - Captura de atajos (`attachCustomKeyEventHandler`) y modo ventana dedicada/PWA (`--app=`) para evitar conflictos con `Ctrl+W`, etc.
  - Persistencia del PTY en backend + buffer de replay al recargar página o cambiar de pestaña.
  - Auto-detección de CLIs instalados (`opencode`, `claude`, `codex`, `gemini`, `agy`) en `PATH` para lanzarlos con un clic en `WAIFU/`.
  - A futuro, opción de **ACP (Agent Client Protocol)** o APIs locales (como `agy acp` u `opencode` HTTP/SSE) si se quisiera UI estructurada en lugar de PTY puro.
- **Referentes Open Source revisados (2026):**
  - `xichan96/dinotty` (**MIT**): terminal multi-dispositivo para `opencode`, `claude`, `codex`; VTE en servidor, persistencia de sesión, atajos configurables, sistema de plugins.
  - `flashclub/agent-deck`: `node-pty` + `xterm.js`, auto-detección de agentes en `PATH`, replay de ~160 KB al reconectar.
  - `hypernewbie/phi`: soporta `opencode`, `claude`, `agy`, `codex`, `pi` con `xterm.js` WebGL y resume de sesiones.
  - `deepsteve/deepsteve` (**MIT**): sesiones PTY en navegador para Claude/Codex/OpenCode.
  - `tlbx-ai/tlbx` (**AGPL-3.0**): soporta Windows (ConPTY) + macOS/Linux (PTY) + ACP (`agy acp`, OpenCode HTTP/SSE, Claude SDK, Codex). *(Solo referencia arquitectónica por licencia AGPL).*
  - `0x0funky/TermHive`: dashboard multi-agente sobre `xterm.js`.

---

## Idea 3: Agente local en el PC del usuario (ej. modelo ~35B como Qwen 35B) `[PENDIENTE / WSEA - OPCIONAL]`
- **Planteamiento:** Correr un LLM local grande (~35B) en el mismo PC para que actúe como agente dentro de WaifuStudio sin depender de APIs/suscripciones externas.
- **Evaluación técnica:**
  - **Saturación de RAM y velocidad (en PC estándar 16–32 GB RAM + GPU 8–12 GB VRAM):**
    - Un modelo denso de ~32B–35B en `Q4_K_M` ocupa **~20–22 GB solo en pesos** + **2–6 GB de KV cache** (con contexto de 16k–32k para `SKILL.md` y tool calls) = **24–28 GB de RAM**.
    - Sumado a ComfyUI + modelos de imagen/vídeo (y el `Qwen3.5-9B` que ya usa `app/llm_server.py` en `:8290`), una PC de 16 GB no puede y una de 32 GB queda al límite / haciendo *swap*.
    - En CPU (`-ngl 0`), un 35B denso va a **~2–5 tok/s** (muy lento para bucles agénticos).
  - **Matiz clave — Modelos MoE (ej. ~30B total / ~3B activos):**
    - Un MoE de ~30B-A3B acelera mucho en CPU (**~12–25 tok/s**) porque solo activa ~3B por token, pero **sigue pidiendo ~18–20 GB de RAM** para alojar todos los expertos.
  - **Dónde sí funciona bien un 35B:**
    1. **PC con 64 GB RAM** (si es MoE en CPU) o **GPU de 24+ GB VRAM** (RTX 3090/4090).
    2. **Mac Apple Silicon con 48–64+ GB de memoria unificada** (ahí la memoria unificada sí da el ancho de banda).
    3. **En Runpod (GPU remota):** si el usuario ya alquila un Pod de 24–48 GB VRAM, puede correr ahí un endpoint OpenAI-compatible para el agente junto con ComfyUI, sin gastar RAM local.
  - **Alternativa ligera local (7B–14B):** cabe en 5–9 GB RAM, pero su fiabilidad en *tool calling* complejo y JSON multi-paso es bastante menor que la de un modelo 30B+ o frontier en la nube.
- **Conclusión preliminar:** Como **opción avanzada** (para PCs con 64 GB RAM, Mac 48+ GB, o apuntando a Runpod/Ollama remoto) tiene sentido; como requisito estándar para el usuario promedio de WaifuStudio (8–12 GB VRAM / 16–32 GB RAM), no es viable por defecto.
- **Estado:** Anotado como opción avanzada/opcional, no prioritaria frente a harness externos o Runpod.

---

## Idea 4: Actualizador de WaifuStudio `[PARCIAL: UI+Git+ZIP remoto COMPLETADA | ZIP local/Beta PENDIENTE]`
- **Estado actual detectado:**
  - Windows (`update.bat` → `install/update.ps1`): solo funciona en instalaciones Git (`git pull --ff-only`), hace backup de `data/` y `ComfyUI/user/`, pero **no actualiza instalaciones ZIP**.
  - Linux (`update.sh --pull`): hace `git pull`, sincroniza `requirements.txt` y reinicia `systemd`, pero **sin backup previo** ni soporte ZIP.
  - No existe botón/flujo de actualización desde la interfaz web.
- **Puntos a definir:**
  - ¿Permitir actualizar desde la propia UI web (aviso de nueva versión + botón)?
  - ¿Soportar actualización automática para usuarios que descargaron ZIP (descarga de release + migración automática de `data/`, `ComfyUI/user/` y `ComfyUI/models/`)?
  - ¿Unificar comportamiento de backup entre Windows, Linux y macOS?
- **Estado:** Pendiente de detallar la idea concreta del usuario. *(Implementado en v3.0.1: botón `Buscar actualizaciones` en el menú `☰` con backup automático y soporte Git/ZIP remoto `zipball_url` en `app/updater.py`, más soporte macOS Cloud).*
- **Ampliación propuesta (Patreon / ZIP-Beta `WSEA`):**
  - Permitir 3 fuentes en el actualizador de la UI:
    1. **Repo Git** (`git pull`, ya soportado en `app/updater.py`).
    2. **Release pública (ZIP remoto)** (ya soportado vía `zipball_url`).
    3. **Archivo ZIP local / Beta Early Access (`WSEA`):** subir o arrastrar el `.zip` descargado desde Patreon (`WaifuStudio-WSEA-X.Y.zip`) desde la UI web.
  - **Ventaja para Patreons:** evita que tengan que descomprimir en otra carpeta y copiar `data/`, `ComfyUI/models/`, `ComfyUI/user/` y `.venv` a mano.
  - **Requisitos técnicos/seguridad:** validar integridad y estructura del ZIP (protección contra *path traversal*, nunca sobrescribir `data/`, `ComfyUI/`, `.venv*/`, `models/`), sincronizar `requirements.txt` si cambió, y conservar backup etiquetado por si el usuario hace *rollback* de `WSEA` a `main` (cuidando compatibilidad de esquema en `data/waifu.db`).

---

## Estrategia Early Access (`WSEA` — Pendiente de configurar por el usuario)
- **Flujo acordado (sin OAuth de Patreon — `[DECISIÓN: ZIP por Drive + chat Patreon]`):**
  1. Crear repositorio privado hermano `gusnion/WaifuStudio-EA` en GitHub y añadirlo como remoto `ea` en local (`git remote add ea git@github-gusnion:gusnion/WaifuStudio-EA.git`).
  2. Trabajar en la rama **`WSEA`** las features beta/experimentales antes de fusionarlas a `main` público (2–4 semanas después).
  3. **Distribución elegida:** empaquetar ZIP limpio (`git archive --format=zip -o WSEAX.Y.zip WSEA`, sin `data/`, `.venv*/`, `ComfyUI/`, `models/`), subirlo a Google Drive y compartir el enlace en los chats de grupo de Patreon (Tier 2+).
     - **Automatización de release (para v3.2+):** al cerrar una versión de lanzamiento, un script/flujo genera automáticamente el ZIP limpio (`WSEA3.2.zip`), lo sube a la carpeta configurada en Google Drive (p. ej. vía `rclone` o CLI de Drive) y devuelve el enlace listo para copiar y publicar en Patreon.
  4. **Integración en UI (pendiente en Idea 4):** añadir soporte de **archivo ZIP local** en el actualizador de WaifuStudio para que el mecenas descargue `WSEA3.2.zip` de Drive, lo seleccione/arrastre en la app y se actualice sin perder su `data/`, `models/` ni `.venv`. *(Nota: evitar descarga directa por URL de Drive desde la app porque Drive interpone pantalla HTML de confirmación).*
  5. Opcional para **Tier 3 (Silla Gamer)**: invitación directa por usuario GitHub al repo privado `WaifuStudio-EA`.
- **Evaluación de llave SSH compartida para modo Early Access en la UI:**
  - **Viabilidad técnica:** Posible mediante Deploy Key (solo lectura) en `WaifuStudio-EA` + `GIT_SSH_COMMAND` en `app/updater.py`, pero **no recomendada** como llave única compartida:
    1. Si un mecenas filtra la llave o cancela Patreon, revocarla rompe el acceso a todos los demás.
    2. Requiere `git` + `ssh` instalados (falla en usuarios de ZIP sin Git en Windows).
    3. Riesgo de bloqueo en GitHub por tráfico de múltiples IPs con una misma Deploy Key.
  - **Alternativas recomendadas:**
    - **Corto plazo (cero fricción):** subir `WaifuStudio-WSEA-X.Y.zip` en Patreon Tier 2 y añadir carga de **ZIP local** en el actualizador de la UI.
    - **1-clic automático sin llave compartida:** invitación individual GitHub (Tier 3) o un Worker/endpoint que valide membresía Patreon / token individual y sirva URL firmada temporal del ZIP `WSEA`.
- **Features reservadas para `WSEA` (no trabajar hasta que el usuario cree el repo privado)**:
  - **Idea 2 / 2b**: Pestaña con terminal PTY integrada (`xterm.js` + auto-detección de `opencode`, `claude`, `codex`, `gemini`, `agy` en `127.0.0.1`).
  - **Idea 3**: Soporte avanzado para LLMs agentes grandes (30B–35B MoE o remotos en RunPod/Ollama).
  - Nuevas integraciones experimentales de vídeo/audio/edición antes de pasar a la versión estable pública.

---

## Hoja de Ruta `v3.2` `[COMPLETADA]`
- **Incluido (`[COMPLETADA]`):**
  1. `[COMPLETADA]` **Lectura de metadatos `ModelSpec` en `.safetensors`**: implementado en `app/routes/models.py`, `app/loras.py`, `app/registry.py` y `static/js/components/loras.js`.
  2. `[COMPLETADA]` **Preview visual latente en vivo**: implementado en `app/progress.py` y `static/js/tabs/image.js` (`/api/jobs/{job_id}/preview`).
  3. `[COMPLETADA]` **Pincel interactivo de máscara**: implementado en `<canvas>` HTML5 nativo (`static/js/components/mask_painter.js`, `static/css/components.css`).
- **Descartado explícitamente de la app base (`[RECHAZADA / DESCARTADA]`):**
  - `[DESCARTADA]` Perfiles de generación guardados (ese valor vive en los **Packs Curados** de presets de Patreon).
  - `[DESCARTADA]` Empaquetado nativo Tauri.

---

## Cierre de tarea `WSEA` — Actualizador ZIP & Release Drive `[COMPLETADA]`
- **Modal de actualización (`#update-modal`)**: implementado con comprobación de GitHub (`GET /api/update/check` / `POST /api/update/apply`) y zona **drag & drop** de ZIPs locales (`POST /api/update/apply_zip`) preservando `data/`, `ComfyUI/`, `.venv*` y `tools/` con backup automático previo.
- **Script de release (`scripts/release_wsea.sh`)**: empaqueta `dist/WSEA<version>.zip` con `git archive`, calcula SHA-256, sube a Google Drive vía `rclone` (`gdrive:WaifuStudio-WSEA`) y genera el bloque listo para Patreon.
