<p align="center">
  <img src="static/waifustudio-icon.png" width="112" alt="WaifuStudio">
</p>

<h1 align="center">WaifuStudio</h1>

<p align="center">
  <strong>Estudio abierto de creación anime para imágenes, personajes OC, edición, audio y vídeo corto.</strong><br>
  Ejecútalo en tu propia GPU local o conecta tu GPU privada en la nube — tu galería y personajes siempre se quedan en tu PC.
</p>

<p align="center">
  <a href="https://github.com/gusnion/WaifuStudio/releases/latest"><img src="https://img.shields.io/badge/versión-3.2.6--hotfix-ff4081.svg" alt="Versión 3.2.6-hotfix"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-blue.svg" alt="Licencia: MIT"></a>
  <img src="https://img.shields.io/badge/Plataformas-Windows%20%7C%20Linux%20%7C%20macOS-76b900.svg" alt="Windows | Linux | macOS">
  <a href="https://github.com/comfyanonymous/ComfyUI"><img src="https://img.shields.io/badge/Motor-ComfyUI-orange.svg" alt="Motor ComfyUI"></a>
  <a href="https://www.patreon.com/gusnon"><img src="https://img.shields.io/badge/Patreon-Apoyar-ff424d.svg" alt="Patreon"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · Español · <a href="README.ja.md">日本語</a> · <a href="README.zh.md">中文</a> · <a href="README.ru.md">Русский</a>
</p>

---

## ¿Por qué WaifuStudio?

- **Estudio creativo todo en uno:** genera imágenes anime, pinta máscaras de inpainting, crea personajes originales (OC) consistentes, edita con referencias, produce audio o vídeo corto, escala resultados y móntalos en un timeline integrado.
- **Privacidad local por defecto:** tu galería, personajes, prompts y base de datos viven siempre en tu equipo. Sin cuentas obligatorias, sin telemetría y sin subir tus obras a servidores de terceros.
- **Tu PC o tu propia GPU en la nube:** enciende ComfyUI bajo demanda en tu GPU NVIDIA local, o conecta tu propia GPU privada en **Google Cloud**, **RunPod**, **Vast.ai** o cualquier servidor ComfyUI remoto (ideal para laptops, macOS o PCs con poca VRAM).
- **Instalación ligera + Model Hub integrado:** el instalador no te obliga a descargar cientos de gigabytes. Explora **Civitai** y **Hugging Face** desde la propia app con semáforo de compatibilidad de VRAM, instala en 1 clic y administra tus modelos instalados por categoría.
- **Interfaz multilingüe:** español, inglés, japonés, chino simplificado y ruso.

---

## Qué puedes hacer

| Módulo | Qué incluye |
|---|---|
| **Imagen** | Generación con modelos Anima 2.9B y SDXL / Illustrious / Pony, zonas de prompt con autocompletado de 91k tags Danbooru, gestor de LoRAs, preview en vivo paso a paso, imagen de referencia (I2I) y **pincel interactivo de máscara** para inpaint. |
| **Modelos (Model Hub)** | Busca e instala modelos de **Civitai** y **Hugging Face** (Imagen, Editores, Vídeo y asistentes LLM en CPU) con semáforo de VRAM, más una pestaña **Instalados** organizada por categoría. |
| **OC Maker** | Crea y organiza personajes originales con catálogo de rasgos, biblioteca de referencias, hojas multivista 4/6/8 y entrenamiento opcional de LoRAs. |
| **Editor** | Edición de imágenes mediante instrucciones en lenguaje natural, hasta 10 imágenes de referencia y pincel interactivo de máscara (Qwen-Image 2.1 y editores compatibles). |
| **Vídeo** | Generación de vídeo desde imagen o primer/último fotograma (Wan 2.2 / MiniMax H3) con perfiles de velocidad y calidad. |
| **Audio** | Generación de voz (Irodori) y sonido ambiental (MMAudio), listos para enviar al timeline. |
| **Estudio / Timeline** | Ordena imágenes, clips y pistas de audio, recorta, aplica transiciones y exporta en MP4. |
| **Upscaler** | Escalado de imagen y vídeo con RealESRGAN, Hires Fix, comparador dividido e interpolación de fotogramas RIFE. |
| **Galería** | Galería local rápida en SQLite con búsqueda, filtros, metadatos de prompt, historial y descarga directa. |
| **Asistente IA de prompts** | LLM local opcional en CPU (0 VRAM usada) para expandir tus ideas a prompts o describir imágenes de referencia. |

---

## Requisitos

WaifuStudio funciona en dos modos — elige el que mejor se adapte a tu equipo:

### Modo A — GPU Local (Windows / Linux)
- **Sistema:** Windows 10/11 (64 bits) o Linux (64 bits).
- **GPU:** NVIDIA con **8 GB+ de VRAM** recomendados (6 GB funciona con `--lowvram` automático para modelos de imagen; 12 GB+ recomendados para vídeo y edición).
- **Espacio en disco:** ~8–15 GB para la app y el motor ComfyUI + el espacio de los modelos que decidas descargar.

### Modo B — GPU Privada en la Nube (Windows / Linux / macOS)
- **Sistema:** Windows 10/11, Linux o macOS (Apple Silicon o Intel).
- **GPU:** no necesitas GPU local — conecta tu propia instancia de **Google Cloud**, **RunPod**, **Vast.ai** o ComfyUI remoto desde el botón **Motor GPU**.
- **Espacio en disco:** ~500 MB para la app web + el espacio de tu galería local.

---

## Instalación

Los instaladores son aislados (no alteran tu Python del sistema) y crean un icono nativo para abrir la app sin necesidad de usar la terminal.

### Windows
```powershell
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
install.bat
```
- Crea el acceso directo `WaifuStudio` con su icono. Haz doble clic en él o ejecuta `start.bat`.
- Para instalación solo en modo Nube (sin GPU NVIDIA local): `install.bat -SkipEngine`.

### Linux
```bash
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
./install.sh
```
- Crea el lanzador en tu menú de aplicaciones y activa el servicio local (`http://127.0.0.1:8765`).
- Para instalar también el motor ComfyUI local y PyTorch CUDA automáticamente: `./install.sh --with-engine`.

### macOS
```bash
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
./install.sh
```
- Crea la aplicación nativa **`~/Applications/WaifuStudio.app`** lista para abrir desde Spotlight o el Dock.
- Recomendado con modo **GPU en la nube** (Google Cloud, RunPod, Vast.ai o servidor ComfyUI remoto).

> ¿Prefieres no usar Git? Descarga el último ZIP desde [Releases](https://github.com/gusnion/WaifuStudio/releases/latest), extráelo en una carpeta limpia (por ejemplo `C:\AI\WaifuStudio`) y ejecuta `install.bat` o `./install.sh`.

---

## Primeros pasos

Al abrir WaifuStudio por primera vez (`http://127.0.0.1:8765`), un tour guiado interactivo de 4 pasos te muestra cómo empezar:

1. **Elige tu GPU:** pulsa **Motor GPU** en la barra superior para encender tu motor local bajo demanda o conectar tu GPU en la nube.
2. **Descarga tu primer modelo:** pulsa **Modelos** para abrir el Model Hub, buscar en Civitai o Hugging Face, comprobar el semáforo de VRAM e instalar en 1 clic.
3. **Describe tu escena:** escribe tu prompt (o usa el selector de tags / asistente IA) y opcionalmente añade un personaje o imagen de referencia.
4. **Genera:** pulsa **Generar** para ver el preview en vivo mientras se crea tu imagen y se guarda automáticamente en tu galería local.

Puedes repetir el tutorial en cualquier momento desde **`☰ → Repetir tutorial`**.

---

## Actualización

Abre **`☰ → Buscar actualizaciones`** dentro de WaifuStudio:
- **Instalaciones con Git:** actualiza en 1 clic con respaldo automático de tu carpeta `data/`.
- **Instalaciones con ZIP:** arrastra y suelta el archivo `.zip` de la nueva versión directamente en el actualizador (tu galería, personajes, modelos y ajustes se conservan intactos).

---

## Privacidad, alcance y licencias de modelos

- **Primero local:** WaifuStudio corre en `127.0.0.1:8765` y no envía telemetría. No expongas los puertos locales (`8765` / `8288`) directamente a internet. Haz copias periódicas de tu carpeta `data/`.
- **Alcance:** proyecto independiente distribuido "tal cual", sin garantías, pensado para usuarios adultos que crean contenido ficticio local y consensuado.
- **Licencias de modelos de terceros:** WaifuStudio usa licencia MIT y **no** incluye pesos de terceros preinstalados. Cada modelo que descargues desde Civitai o Hugging Face (Anima, SDXL, Qwen-Image, Wan, etc.) mantiene su propia licencia — revisa siempre sus términos antes de cualquier uso comercial.

---

## Créditos y referencias

WaifuStudio se apoya en proyectos abiertos y contribuciones de la comunidad:

- **[ComfyUI](https://github.com/comfyanonymous/ComfyUI)** — motor modular de difusión basado en nodos.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** — motor local en CPU para asistentes LLM y visión.
- **[FastAPI](https://fastapi.tiangolo.com/)**, **[PyTorch](https://pytorch.org/)**, **[uv](https://github.com/astral-sh/uv)** y **[FFmpeg](https://ffmpeg.org/)** — infraestructura web, inferencia, entornos aislados y multimedia.
- **Ecosistemas abiertos de modelos:** Anima, Stable Diffusion XL / Illustrious / Pony, Qwen-Image, Wan 2.2, MiniMax H3, Irodori, MMAudio, RealESRGAN y RIFE.
- **Comunidad:** taxonomía de tags Danbooru y **Artelive** por su investigación de workflows Wan 2.2 para GPUs de 8 GB.

Consulta [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) para ver todos los avisos y licencias de terceros, y [`CHANGELOG.md`](CHANGELOG.md) para el historial de versiones.

---

## Apoyo y licencia

WaifuStudio es **100% gratuito y de código abierto** bajo la **[Licencia MIT](LICENSE)**.

Si WaifuStudio te resulta útil y quieres apoyar el desarrollo continuo, la documentación y los packs curados de la comunidad:

- **Patreon:** [patreon.com/gusnon](https://www.patreon.com/gusnon) *(completamente opcional — la aplicación principal siempre es libre y gratuita)*
