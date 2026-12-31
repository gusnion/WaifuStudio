<p align="center">
  <img src="static/waifustudio-icon.png" width="112" alt="WaifuStudio">
</p>

<h1 align="center">WaifuStudio</h1>

<p align="center">
  <strong>Open-source anime creation studio for images, characters, editing, audio and short video.</strong><br>
  Run locally on your own GPU or connect your private Cloud GPU — your gallery and characters always stay on your PC.
</p>

<p align="center">
  <a href="https://github.com/gusnion/WaifuStudio/releases/latest"><img src="https://img.shields.io/badge/version-3.2.6--hotfix-ff4081.svg" alt="Version 3.2.6-hotfix"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux%20%7C%20macOS-76b900.svg" alt="Windows | Linux | macOS">
  <a href="https://github.com/comfyanonymous/ComfyUI"><img src="https://img.shields.io/badge/Powered%20by-ComfyUI-orange.svg" alt="Powered by ComfyUI"></a>
  <a href="https://www.patreon.com/gusnon"><img src="https://img.shields.io/badge/Patreon-Support-ff424d.svg" alt="Patreon"></a>
</p>

<p align="center">
  English · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <a href="README.zh.md">中文</a> · <a href="README.ru.md">Русский</a>
</p>

---

## Why WaifuStudio?

- **All-in-one creative studio:** generate anime images, paint inpaint masks, build consistent original characters (OCs), edit with references, generate audio or short video, upscale, and assemble everything in a built-in timeline.
- **Local privacy by default:** your gallery, characters, prompts and database live exclusively on your computer. No accounts, no telemetry, no third-party cloud storing your artwork.
- **Your PC or your own Cloud GPU:** run ComfyUI on demand on your local NVIDIA GPU, or connect your own private GPU on **Google Cloud**, **RunPod**, **Vast.ai**, or any remote ComfyUI server (great for laptops, macOS, or low-VRAM PCs).
- **Lightweight install + built-in Model Hub:** the installer does not force massive model downloads. Browse **Civitai** and **Hugging Face** directly inside the app with VRAM compatibility badges, install in one click, and manage your installed models by category.
- **Multilingual interface:** English, Spanish, Japanese, Simplified Chinese, and Russian.

---

## Features

| Module | What you can do |
|---|---|
| **Image** | Generate with Anima 2.9B and SDXL / Illustrious / Pony checkpoints, prompt zones with 91k Danbooru tag autocomplete, LoRA manager, live sampling preview, reference image-to-image, and **interactive mask brush** for inpainting. |
| **Model Hub** | Search and install models from **Civitai** and **Hugging Face** (Image, Editors, Video, and CPU LLM assistants) with VRAM fit indicators, plus an **Installed** manager grouped by category. |
| **OC Maker** | Create and organize original characters with traits, reference libraries, 4/6/8 multiview sheets, and optional LoRA training. |
| **Editor** | Edit images using natural-language instructions, up to 10 reference images, and an interactive mask brush (Qwen-Image 2.1 and compatible editors). |
| **Video** | Image-to-video and first/last-frame video generation (Wan 2.2 / MiniMax H3) with speed/quality profiles. |
| **Audio** | Voice generation (Irodori) and ambient sound/foley (MMAudio), with stems ready to send to the timeline. |
| **Studio / Timeline** | Arrange images, clips and audio tracks, trim, fade, and export to MP4. |
| **Upscaler** | RealESRGAN image/video upscaling, Hires Fix, split-screen comparator, and RIFE frame interpolation. |
| **Gallery** | Fast local SQLite gallery with search, filters, prompt metadata, lineage, and instant downloads. |
| **AI Prompt Assistant** | Optional local LLM running on CPU (0 VRAM used) to expand ideas into prompts or describe reference images. |

---

## System Requirements

WaifuStudio works in two modes — pick the one that fits your hardware:

### Mode A — Local GPU (Windows / Linux)
- **OS:** Windows 10/11 (64-bit) or Linux (64-bit).
- **GPU:** NVIDIA GPU with **8 GB+ VRAM** recommended (6 GB works with automatic `--lowvram` for image models; 12 GB+ recommended for video/editing).
- **Storage:** ~8–15 GB for the app and ComfyUI engine + space for the models you choose to download.

### Mode B — Private Cloud GPU (Windows / Linux / macOS)
- **OS:** Windows 10/11, Linux, or macOS (Apple Silicon or Intel).
- **GPU:** None required locally — connect your own **Google Cloud**, **RunPod**, **Vast.ai**, or remote ComfyUI instance from the **GPU** button in the top bar.
- **Storage:** ~500 MB for the web app + space for your local gallery.

---

## Installation

Installers are self-contained, do not modify your system Python, and create a clickable app icon so you do not need to use the terminal after setup.

### Windows
```powershell
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
install.bat
```
- Creates a desktop shortcut (`WaifuStudio`). Double-click it or run `start.bat` to open the app.
- For Cloud-only installs without a local NVIDIA GPU: `install.bat -SkipEngine`.

### Linux
```bash
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
./install.sh
```
- Creates an app launcher in your desktop menu and starts the background service (`http://127.0.0.1:8765`).
- To also install the local ComfyUI engine and CUDA PyTorch automatically: `./install.sh --with-engine`.

### macOS
```bash
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
./install.sh
```
- Creates a native **`~/Applications/WaifuStudio.app`** bundle you can launch from Spotlight or your Dock.
- Recommended with **Cloud GPU** mode (Google Cloud, RunPod, Vast.ai, or a remote ComfyUI server).

> Prefer not to use Git? Download the latest ZIP from [Releases](https://github.com/gusnion/WaifuStudio/releases/latest), extract it to a clean folder (e.g. `C:\AI\WaifuStudio`), and run `install.bat` or `./install.sh`.

---

## Quick Start

When you open WaifuStudio (`http://127.0.0.1:8765`), an interactive 4-step tour walks you through the basics:

1. **Choose your GPU:** click **GPU** in the top bar to start your local ComfyUI engine on demand or connect your own Cloud GPU.
2. **Download your first model:** click **Models** to open the Model Hub, browse Civitai or Hugging Face, check the green VRAM badge, and click **Install**.
3. **Write your prompt:** describe your scene (or use the tag picker / AI assistant) and optionally load a character or reference image.
4. **Generate:** click **Generate** to watch the live preview form and save the result automatically to your local gallery.

You can replay the tour anytime from **`☰ → Replay tutorial`**.

---

## Updating

Open **`☰ → Check for updates`** inside WaifuStudio:
- **Git installations:** update in one click with automatic backup of your `data/` folder.
- **ZIP installations:** drag and drop a release `.zip` directly into the updater modal (your gallery, characters, models and settings are preserved automatically).

---

## Privacy, Safety & Model Licenses

- **Local-first:** WaifuStudio runs on `127.0.0.1:8765` and does not send telemetry. Do not expose local ports (`8765` / `8288`) directly to the public internet. Keep periodic backups of your `data/` folder.
- **Intended audience:** independent creative software provided "as is", without warranties, designed for adult users creating local, consensual fictional content.
- **Third-party model licenses:** WaifuStudio itself is MIT-licensed and ships **without** preinstalled third-party weights. Each model you download from Civitai or Hugging Face (such as Anima, SDXL, Qwen-Image, or Wan) carries its own license — always verify a model's terms before commercial use.

---

## Credits & References

WaifuStudio is built on top of outstanding open-source projects and community work:

- **[ComfyUI](https://github.com/comfyanonymous/ComfyUI)** — modular node-based diffusion engine.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** — local CPU LLM and vision inference runtime.
- **[FastAPI](https://fastapi.tiangolo.com/)**, **[PyTorch](https://pytorch.org/)**, **[uv](https://github.com/astral-sh/uv)** & **[FFmpeg](https://ffmpeg.org/)** — core web, ML, packaging, and media tooling.
- **Open model ecosystems:** Anima, Stable Diffusion XL / Illustrious / Pony, Qwen-Image, Wan 2.2, MiniMax H3, Irodori, MMAudio, RealESRGAN, and RIFE.
- **Community contributions:** Danbooru tag taxonomy and **Artelive** for Wan 2.2 low-VRAM workflow research.

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for full third-party licenses and notices, and [`CHANGELOG.md`](CHANGELOG.md) for release history.

---

## Support & License

WaifuStudio is **100% free and open-source** under the **[MIT License](LICENSE)**.

If you find WaifuStudio useful and want to support ongoing development, documentation, and curated community packs:

- **Patreon:** [patreon.com/gusnon](https://www.patreon.com/gusnon) *(completely optional — the full core app is always free and open-source)*
