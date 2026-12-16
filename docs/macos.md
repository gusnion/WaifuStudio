# WaifuStudio en macOS (Webapp local + GPU en la Nube)

En macOS (Apple Silicon M1/M2/M3/M4 o Intel), WaifuStudio funciona como **Webapp local** (`http://127.0.0.1:8765`) conectada a tu **GPU en la Nube** (**RunPod**, **Google Cloud L4/A100** o **Vast.ai**): tu galería SQLite, personajes OC y configuración viven **siempre en tu Mac**, y solo el cálculo gráfico corre en tu GPU remota.

## Requisitos previos

- macOS con **Python 3.11+** (o deja que `install.sh` lo gestione con `uv`).
- *(Opcional)* **FFmpeg** para exportar vídeo en **Timeline / Estudio**:
  ```bash
  brew install ffmpeg
  ```

## Instalación

```bash
chmod +x install.sh
./install.sh
```

`install.sh` detecta `Darwin`, crea un entorno aislado en `.venv-macos`, instala las dependencias de `requirements.txt`, omite `systemd`/`.desktop` automáticamente y abre `http://127.0.0.1:8765`.

## Uso diario

- **Abrir la Webapp** (arranca el servidor si estaba detenido y abre Firefox o tu navegador por defecto):
  ```bash
  ./open_webapp.sh
  ```
- **Arrancar / Detener en segundo plano**:
  ```bash
  ./start.sh
  ./stop.sh
  ```
- **Diagnóstico de salud**:
  ```bash
  ./healthcheck.sh
  ```
- **Configurar tu GPU en la Nube**: pulsa **GPU** en la barra superior y elige **RunPod**, **Google Cloud** o **Otra Nube** (Vast.ai).

## Actualizar WaifuStudio

Puedes actualizar desde la propia interfaz en el menú **`☰ → Buscar actualizaciones`** o desde terminal (con respaldo automático previo de `data/waifu.db` y configuraciones):

```bash
./update.sh --pull
```
