# WaifuStudio en Linux (Guía Rápida v3.0)

WaifuStudio funciona de forma nativa en Linux (Debian, Ubuntu, Arch, Fedora) manteniendo 100% intacta la compatibilidad con Windows (`install.bat`).

## Instalación en 1 comando

```bash
git clone https://github.com/gusnion/WaifuStudio.git
cd WaifuStudio
./install.sh
```

Opciones útiles:
- `./install.sh --no-open`: instala sin abrir el navegador automáticamente.
- `./install.sh --skip-desktop`: omite el acceso directo `.desktop`.
- `./install.sh --skip-service`: omite el servicio `systemd --user`.

## Uso diario

- **Abrir webapp**: busca **WaifuStudio** en tu menú de aplicaciones o ejecuta `./open_webapp.sh`.
- **Actualizar código y reiniciar servicio**: `./update.sh` (o `./update.sh --pull` para traer cambios de GitHub).
- **Diagnóstico**: `./healthcheck.sh`.
- **Arranque/parada manual sin systemd**: `./start.sh` y `./stop.sh`.

## Modo GPU Local vs Mi Nube Privada

Al abrir **`http://127.0.0.1:8765`**, el **Wizard inicial** (también accesible desde el botón **GPU** en la barra superior) te permite elegir:
1. **En mi PC (Local)**: usa tu GPU NVIDIA local y la carpeta `ComfyUI/models/` (o `ComfyUI/extra_model_paths.yaml` para compartir una biblioteca de modelos externa).
2. **En mi propia Nube (Privado)**: tu galería (`data/waifu.db`, `data/gallery/`), personajes OC y prompts se quedan en tu PC; solo alquilas GPU en tu propia cuenta de **Google Cloud**, **RunPod** o **Vast.ai / URL Remota**.
