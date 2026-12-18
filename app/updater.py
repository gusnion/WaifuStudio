"""Actualizador seguro de WaifuStudio con respaldo automatico de estado de usuario."""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from app import __version__
from app.config import APP_ROOT, load_config

MAX_ZIP_BYTES = 64 * 1024 * 1024

GITHUB_REPO = "gusnion/WaifuStudio"
GITHUB_LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_TAGS_URL = f"https://api.github.com/repos/{GITHUB_REPO}/tags"

BACKUP_FILES = ("waifu.db", "cloud_config.json", "hub_config.json", "preprompts.json")
SAFE_CODE_DIRS = frozenset({"app", "static", "templates", "registry", "workflows", "scripts", "cloud", "docs"})
SAFE_ROOT_PATTERNS = ("*.sh", "*.bat", "requirements*.txt", "README*.md", "CHANGELOG.md")
ALLOWED_ZIP_HOSTS = frozenset({"github.com", "api.github.com", "codeload.github.com"})

HttpFn = Callable[[str, str, dict[str, str], float], tuple[int, bytes]]
RunFn = Callable[[list[str]], subprocess.CompletedProcess]


def _default_http(method: str, url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:
        raise RuntimeError(f"Error de red ({url}): {exc}") from exc


def _default_run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def _parse_ver(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    return tuple(nums) if nums else (0,)


def _is_newer(latest: str, current: str) -> bool:
    a = list(_parse_ver(latest))
    b = list(_parse_ver(current))
    width = max(len(a), len(b))
    a.extend([0] * (width - len(a)))
    b.extend([0] * (width - len(b)))
    return tuple(a) > tuple(b)


def _is_safe_root_file(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pat) for pat in SAFE_ROOT_PATTERNS)


def _is_safe_rel_parts(parts: tuple[str, ...]) -> bool:
    if not parts:
        return False
    if any(p in ("", ".", "..") or p.startswith("/") or "\\" in p for p in parts):
        return False
    if len(parts) == 1:
        return _is_safe_root_file(parts[0])
    return parts[0] in SAFE_CODE_DIRS


def backup_user_state(data_dir: Path) -> Path:
    """Respalda archivos criticos del usuario sin tocar data/gallery/ ni ComfyUI/models/."""
    data_path = Path(data_dir)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backups_root = data_path / "backups"
    backups_root.mkdir(parents=True, exist_ok=True)
    backup_dir = backups_root / f"pre-update-{stamp}"
    idx = 1
    while backup_dir.exists():
        backup_dir = backups_root / f"pre-update-{stamp}-{idx}"
        idx += 1
    backup_dir.mkdir(parents=True, exist_ok=True)
    for fname in BACKUP_FILES:
        src = data_path / fname
        if src.is_file():
            shutil.copy2(src, backup_dir / fname)
    return backup_dir


def check_for_update(
    *,
    current_version: str = __version__,
    app_root: Path | None = None,
    http_fn: HttpFn | None = None,
) -> dict[str, Any]:
    root = Path(app_root) if app_root is not None else APP_ROOT
    install_kind = "git" if (root / ".git").exists() else "zip"
    http = http_fn if http_fn is not None else _default_http
    headers = {
        "User-Agent": f"WaifuStudio/{current_version}",
        "Accept": "application/vnd.github+json",
    }

    latest = ""
    release_url = f"https://github.com/{GITHUB_REPO}/releases"
    zipball_url = ""

    status, raw = http("GET", GITHUB_LATEST_URL, headers, 15.0)
    if 200 <= status < 300:
        try:
            rel = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(rel, dict):
                latest = str(rel.get("tag_name") or rel.get("name") or "").strip()
                release_url = str(rel.get("html_url") or release_url).strip()
                zipball_url = str(rel.get("zipball_url") or "").strip()
        except ValueError:
            pass
    elif status != 404:
        raise RuntimeError(f"GitHub HTTP {status}")

    if not latest:
        t_status, t_raw = http("GET", GITHUB_TAGS_URL, headers, 15.0)
        if not (200 <= t_status < 300):
            raise RuntimeError(f"GitHub tags HTTP {t_status}")
        try:
            tags = json.loads(t_raw.decode("utf-8", "replace"))
        except ValueError as exc:
            raise RuntimeError("Respuesta invalida de GitHub tags") from exc
        if isinstance(tags, list) and tags and isinstance(tags[0], dict):
            latest = str(tags[0].get("name") or "").strip()
            zipball_url = str(tags[0].get("zipball_url") or "").strip()
            if latest:
                release_url = f"https://github.com/{GITHUB_REPO}/releases/tag/{latest}"

    if not latest:
        latest = current_version

    return {
        "ok": True,
        "current": current_version,
        "latest": latest,
        "update_available": _is_newer(latest, current_version),
        "install_kind": install_kind,
        "release_url": release_url,
        "zipball_url": zipball_url,
    }


def _validate_zip_url(url: str) -> str:
    clean = str(url or "").strip()
    parsed = urllib.parse.urlparse(clean)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_ZIP_HOSTS or not parsed.path:
        raise ValueError("URL de actualizacion invalida: solo se permiten enlaces HTTPS de github.com")
    return clean


def _extract_safe_zip(root: Path, zf: zipfile.ZipFile) -> int:
    root_resolved = root.resolve()
    updated_files = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        raw_parts = PurePosixPath(info.filename).parts
        if not raw_parts:
            continue
        first = raw_parts[0]
        if (
            len(raw_parts) > 1
            and first not in SAFE_CODE_DIRS
            and not _is_safe_root_file(first)
            and first not in ("data", "ComfyUI", "tools")
            and not first.startswith(".venv")
        ):
            rel_parts = raw_parts[1:]
        else:
            rel_parts = raw_parts

        if not _is_safe_rel_parts(rel_parts):
            continue

        dest = (root_resolved / Path(*rel_parts)).resolve()
        if not dest.is_relative_to(root_resolved):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(zf.read(info.filename))
        updated_files += 1
    return updated_files


def apply_local_zip(app_root: Path, data_dir: Path, raw_zip: bytes) -> dict[str, Any]:
    """Aplica un paquete ZIP local (GitHub o WSEA Patreon) preservando data/, ComfyUI/, .venv* y tools/."""
    if not raw_zip:
        raise ValueError("Archivo ZIP vacio")
    if len(raw_zip) > MAX_ZIP_BYTES:
        raise ValueError("Archivo ZIP excede el limite maximo de 64 MB")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    except zipfile.BadZipFile as exc:
        raise ValueError("El archivo subido no es un ZIP valido") from exc

    backup_dir = backup_user_state(Path(data_dir))
    with zf:
        files_updated = _extract_safe_zip(Path(app_root), zf)

    return {
        "ok": True,
        "install_kind": "zip_local",
        "files_updated": files_updated,
        "backup_dir": str(backup_dir),
        "restart_required": True,
        "message": "Actualizacion ZIP aplicada con respaldo previo. Reinicia WaifuStudio para aplicar los cambios.",
    }


def apply_update(
    app_root: Path,
    data_dir: Path,
    *,
    zipball_url: str = "",
    run_fn: RunFn | None = None,
    http_fn: HttpFn | None = None,
) -> dict[str, Any]:
    root = Path(app_root)
    backup_dir = backup_user_state(Path(data_dir))
    install_kind = "git" if (root / ".git").exists() else "zip"

    if install_kind == "git":
        runner = run_fn if run_fn is not None else _default_run
        proc = runner(["git", "-C", str(root), "pull", "--ff-only"])
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "git pull fallo").strip()
            raise RuntimeError(f"Error ejecutando git pull: {detail[:300]}")
        return {
            "ok": True,
            "install_kind": "git",
            "backup_dir": str(backup_dir),
            "restart_required": True,
            "message": "Actualizacion aplicada con respaldo previo. Reinicia WaifuStudio para aplicar los cambios.",
        }

    url = _validate_zip_url(zipball_url)
    http = http_fn if http_fn is not None else _default_http
    headers = {"User-Agent": f"WaifuStudio/{__version__}"}
    status, raw = http("GET", url, headers, 60.0)
    if not (200 <= status < 300):
        raise RuntimeError(f"Error descargando actualizacion (HTTP {status})")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise RuntimeError("El paquete de actualizacion no es un ZIP valido") from exc

    with zf:
        updated_files = _extract_safe_zip(root, zf)

    return {
        "ok": True,
        "install_kind": "zip",
        "backup_dir": str(backup_dir),
        "restart_required": True,
        "updated_files": updated_files,
        "message": "Actualizacion ZIP aplicada con respaldo previo. Reinicia WaifuStudio para aplicar los cambios.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Actualizador seguro de WaifuStudio")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="Comprobar actualizaciones disponibles")
    group.add_argument("--apply", action="store_true", help="Aplicar actualizacion (Git o ZIP)")
    group.add_argument("--zip", dest="zip_path", help="Aplicar paquete ZIP local (WSEA o GitHub)")
    args = parser.parse_args(argv)

    cfg = load_config()
    try:
        if args.check:
            res = check_for_update(app_root=APP_ROOT)
        elif args.zip_path:
            raw = Path(args.zip_path).read_bytes()
            res = apply_local_zip(APP_ROOT, cfg.data_dir, raw)
        else:
            zip_url = ""
            if not (APP_ROOT / ".git").exists():
                info = check_for_update(app_root=APP_ROOT)
                zip_url = str(info.get("zipball_url") or "")
            res = apply_update(APP_ROOT, cfg.data_dir, zipball_url=zip_url)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
