"""Gestion de GPU en la nube (Google Cloud Compute Engine + remoto generico)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

RunFn = Callable[[list[str]], subprocess.CompletedProcess]
PopenFn = Callable[[list[str]], Any]

_SAFE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}$")
_VALID_MODES = ("local", "gcp", "runpod", "remote")
_VALID_PROVISIONING = ("SPOT", "STANDARD")
_AUTO_GCP_ZONES = (
    "us-east4-a",
    "us-east4-c",
    "us-central1-a",
    "us-central1-b",
    "us-west1-a",
    "us-east1-b",
)

# Tarifas orientativas USD/hora para GPUs en GCP (us-central1)
_HOURLY_RATES_USD = {
    ("n1-standard-4-t4", "SPOT"): 0.14,
    ("n1-standard-4-t4", "STANDARD"): 0.45,
    ("g2-standard-4", "SPOT"): 0.24,
    ("g2-standard-4", "STANDARD"): 0.71,
    ("g2-standard-8", "SPOT"): 0.30,
    ("g2-standard-8", "STANDARD"): 0.85,
    ("g2-standard-12", "SPOT"): 0.36,
    ("g2-standard-12", "STANDARD"): 1.05,
    ("a2-highgpu-1g", "SPOT"): 1.15,
    ("a2-highgpu-1g", "STANDARD"): 3.48,
    ("a2-ultragpu-1g", "SPOT"): 1.60,
    ("a2-ultragpu-1g", "STANDARD"): 4.90,
}


@dataclass
class CloudConfig:
    mode: str = "local"
    remote_url: str = ""
    remote_auth: str = ""
    project_id: str = ""
    zone: str = "us-east4-c"
    instance_name: str = "waifu-gpu-l4"
    machine_type: str = "g2-standard-12"
    provisioning_model: str = "SPOT"
    disk_gb: int = 250
    local_port: int = 8288
    remote_port: int = 8188
    idle_shutdown_min: int = 20
    runpod_api_key: str = ""
    runpod_pod_id: str = ""
    runpod_gpu_type: str = "NVIDIA GeForce RTX 4090"
    wizard_completed: bool = False

    def to_public_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["has_remote_auth"] = bool(self.remote_auth)
        data["remote_auth"] = ""
        data["has_runpod_key"] = bool(self.runpod_api_key)
        data["runpod_api_key"] = ""
        return data


def _default_run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def _default_popen(cmd: list[str]) -> subprocess.Popen:
    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
    )


class CloudManager:
    """Controla configuracion cloud, ciclo de vida de VM GCP y tunel SSH."""

    def __init__(
        self,
        data_dir: Path,
        *,
        run_fn: RunFn | None = None,
        popen_fn: PopenFn | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.config_path = self.data_dir / "cloud_config.json"
        self._run = run_fn if run_fn is not None else _default_run
        self._popen = popen_fn if popen_fn is not None else _default_popen
        self._tunnel_proc: Any = None
        self.session_started_at: float | None = None
        self.config = self.load()

    def load(self) -> CloudConfig:
        if not self.config_path.is_file():
            return CloudConfig()
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return CloudConfig()
        if not isinstance(raw, dict):
            return CloudConfig()
        defaults = asdict(CloudConfig())
        merged = {k: raw.get(k, v) for k, v in defaults.items()}
        if merged["mode"] not in _VALID_MODES:
            merged["mode"] = "local"
        if str(merged["provisioning_model"]).upper() not in _VALID_PROVISIONING:
            merged["provisioning_model"] = "SPOT"
        else:
            merged["provisioning_model"] = str(merged["provisioning_model"]).upper()
        return CloudConfig(**merged)

    def save(self, updates: dict[str, Any] | None = None) -> CloudConfig:
        cur = asdict(self.config)
        if updates:
            for key, val in updates.items():
                if key not in cur or val is None:
                    continue
                if key == "mode":
                    val = str(val).strip().lower()
                    if val not in _VALID_MODES:
                        raise ValueError(f"mode invalido: {val!r}")
                elif key == "provisioning_model":
                    val = str(val).strip().upper()
                    if val not in _VALID_PROVISIONING:
                        raise ValueError(f"provisioning_model invalido: {val!r}")
                elif key in ("project_id", "zone", "instance_name", "machine_type"):
                    val = str(val).strip()
                    if key == "project_id" and not val:
                        cur[key] = ""
                        continue
                    if not _SAFE_ID.match(val):
                        raise ValueError(f"{key} invalido: {val!r}")
                elif key in ("disk_gb", "local_port", "remote_port", "idle_shutdown_min"):
                    val = int(val)
                    if val <= 0:
                        raise ValueError(f"{key} debe ser > 0")
                elif key in ("remote_url", "remote_auth", "runpod_api_key", "runpod_pod_id", "runpod_gpu_type"):
                    val = str(val).strip()
                elif key == "wizard_completed":
                    val = bool(val)
                cur[key] = val
        self.config = CloudConfig(**cur)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(asdict(self.config), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return self.config

    @staticmethod
    def gcloud_path() -> str | None:
        found = shutil.which("gcloud")
        if found:
            return found
        home_bin = Path.home() / ".local" / "bin" / "gcloud"
        if home_bin.is_file():
            return str(home_bin)
        return None

    def tunnel_alive(self) -> bool:
        if self._tunnel_proc is None:
            return False
        poll = getattr(self._tunnel_proc, "poll", None)
        return poll() is None if callable(poll) else True

    def close_tunnel(self) -> None:
        if self._tunnel_proc is None:
            return
        try:
            self._tunnel_proc.terminate()
        except Exception:
            pass
        self._tunnel_proc = None

    def active_account(self) -> str:
        gcloud = self.gcloud_path()
        if not gcloud:
            return ""
        try:
            proc = self._run([gcloud, "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"])
            if proc.returncode == 0:
                return (proc.stdout or "").strip().splitlines()[0].strip() if (proc.stdout or "").strip() else ""
        except Exception:
            pass
        return ""

    def launch_auth_login(self) -> dict[str, Any]:
        gcloud = self.gcloud_path()
        if not gcloud:
            raise RuntimeError("gcloud CLI no encontrado; instala Google Cloud SDK primero")
        self._popen([gcloud, "auth", "login"])
        return {
            "ok": True,
            "message": "Se abrio el inicio de sesion de Google Cloud en tu navegador. Al completar, vuelve y pulsa Guardar/Encender.",
        }

    def check_quota(self) -> dict[str, Any]:
        gcloud = self.gcloud_path()
        cfg = self.config
        quota_url = (
            f"https://console.cloud.google.com/iam-admin/quotas?project={cfg.project_id}"
            if cfg.project_id
            else "https://console.cloud.google.com/iam-admin/quotas"
        )
        if not gcloud:
            return {"ok": False, "gcloud_installed": False, "global_gpu_limit": 0, "quota_url": quota_url, "error": "gcloud CLI no instalado"}
        if not cfg.project_id:
            return {"ok": False, "gcloud_installed": True, "global_gpu_limit": 0, "quota_url": quota_url, "error": "Configura tu Proyecto GCP"}
        proc = self._run([gcloud, "compute", "project-info", "describe", f"--project={cfg.project_id}", "--format=json"])
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[:260]
            return {"ok": False, "gcloud_installed": True, "global_gpu_limit": 0, "quota_url": quota_url, "error": err}
        try:
            data = json.loads(proc.stdout or "{}")
        except ValueError:
            return {"ok": False, "gcloud_installed": True, "global_gpu_limit": 0, "quota_url": quota_url, "error": "JSON invalido"}
        limit = 0
        for q in data.get("quotas") or []:
            if isinstance(q, dict) and q.get("metric") == "GPUS_ALL_REGIONS":
                limit = int(float(q.get("limit") or 0))
                break
        return {
            "ok": True,
            "gcloud_installed": True,
            "global_gpu_limit": limit,
            "l4_ready": limit >= 1,
            "quota_url": quota_url,
        }

    def create_vm_auto_zone(self, script_dir: Path) -> dict[str, Any]:
        gcloud = self.gcloud_path()
        if not gcloud:
            raise RuntimeError("gcloud CLI no encontrado")
        cfg = self.config
        if not cfg.project_id:
            raise RuntimeError("Configura tu Proyecto GCP antes de crear la VM")
        startup_path = script_dir / "startup_vm.sh"
        if not startup_path.is_file():
            raise RuntimeError(f"No se encontro {startup_path}")

        is_t4 = cfg.machine_type == "n1-standard-4-t4"
        real_machine = "n1-standard-4" if is_t4 else cfg.machine_type
        zones_to_try = [cfg.zone] + [z for z in _AUTO_GCP_ZONES if z != cfg.zone]
        last_err = ""
        for zone in zones_to_try:
            cmd = [
                gcloud, "compute", "instances", "create", cfg.instance_name,
                f"--project={cfg.project_id}",
                f"--zone={zone}",
                f"--machine-type={real_machine}",
                "--maintenance-policy=TERMINATE",
                "--image-family=common-cu129-ubuntu-2404-nvidia-580",
                "--image-project=deeplearning-platform-release",
                f"--boot-disk-size={cfg.disk_gb}GB",
                "--boot-disk-type=pd-balanced",
                f"--metadata=install-nvidia-driver=True,waifu-idle-min={cfg.idle_shutdown_min}",
                f"--metadata-from-file=startup-script={startup_path}",
                "--scopes=cloud-platform",
                "--quiet",
            ]
            if is_t4:
                cmd.append("--accelerator=type=nvidia-tesla-t4,count=1")
            if cfg.provisioning_model == "SPOT":
                cmd.extend(["--provisioning-model=SPOT", "--instance-termination-action=STOP"])
            proc = self._run(cmd)
            if proc.returncode == 0:
                self.save({"zone": zone})
                return {"ok": True, "zone": zone, "instance_name": cfg.instance_name, "machine_type": cfg.machine_type}
            last_err = (proc.stderr or proc.stdout or "").strip()
            if "ZONE_RESOURCE_POOL_EXHAUSTED" not in last_err and "does not exist in zone" not in last_err:
                break
        raise RuntimeError(f"No se pudo crear VM en ninguna zona: {last_err[:280]}")

    def vm_status(self) -> dict[str, Any]:
        gcloud = self.gcloud_path()
        if not gcloud:
            return {
                "vm_state": "NO_GCLOUD",
                "gcloud_installed": False,
                "detail": "gcloud CLI no encontrado en PATH",
            }
        cfg = self.config
        if not cfg.project_id:
            return {
                "vm_state": "NO_PROJECT",
                "gcloud_installed": True,
                "detail": "Configura tu Proyecto GCP primero",
            }
        cmd = [
            gcloud,
            "compute",
            "instances",
            "describe",
            cfg.instance_name,
            f"--zone={cfg.zone}",
            f"--project={cfg.project_id}",
            "--format=json",
        ]
        try:
            proc = self._run(cmd)
        except Exception as exc:
            return {"vm_state": "ERROR", "gcloud_installed": True, "detail": str(exc)}
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            if "NOT_FOUND" in err or "was not found" in err:
                return {"vm_state": "NOT_FOUND", "gcloud_installed": True, "detail": err[:240]}
            return {"vm_state": "ERROR", "gcloud_installed": True, "detail": err[:240]}
        try:
            data = json.loads(proc.stdout or "{}")
        except ValueError:
            return {"vm_state": "ERROR", "gcloud_installed": True, "detail": "JSON invalido"}
        state = str(data.get("status") or "UNKNOWN").upper()
        mtype = str(data.get("machineType") or "").rsplit("/", 1)[-1]
        return {
            "vm_state": state,
            "gcloud_installed": True,
            "machine_type": mtype or cfg.machine_type,
            "zone": cfg.zone,
            "instance_name": cfg.instance_name,
        }

    def start_vm_and_tunnel(self, engine: Any) -> dict[str, Any]:
        gcloud = self.gcloud_path()
        if not gcloud:
            raise RuntimeError("gcloud CLI no encontrado; instala Google Cloud SDK primero")
        cfg = self.config
        if not cfg.project_id:
            raise RuntimeError("Ingresa tu Proyecto GCP antes de encender la VM")
        # Sincronizar machine_type en GCP si la VM esta detenida y el usuario cambio de maquina
        real_machine = "n1-standard-4" if cfg.machine_type == "n1-standard-4-t4" else cfg.machine_type
        vm_info = self.vm_status()
        if vm_info.get("vm_state") == "TERMINATED" and vm_info.get("machine_type") != real_machine:
            self._run([
                gcloud, "compute", "instances", "set-machine-type",
                cfg.instance_name, f"--zone={cfg.zone}", f"--project={cfg.project_id}",
                f"--machine-type={real_machine}", "--quiet",
            ])

        start_cmd = [
            gcloud,
            "compute",
            "instances",
            "start",
            cfg.instance_name,
            f"--zone={cfg.zone}",
            f"--project={cfg.project_id}",
            "--quiet",
        ]
        proc = self._run(start_cmd)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "error al iniciar VM").strip()
            if "ZONE_RESOURCE_POOL_EXHAUSTED" in detail:
                raise RuntimeError(
                    f"Sin stock de {cfg.machine_type} ({cfg.provisioning_model}) en {cfg.zone} en este momento. "
                    "Prueba cambiar a g2-standard-8 / STANDARD o reintentar en unos minutos."
                )
            raise RuntimeError(f"No se pudo encender VM {cfg.instance_name}: {detail[:300]}")
        self.close_tunnel()
        ssh_cmd = [
            gcloud,
            "compute",
            "ssh",
            cfg.instance_name,
            f"--zone={cfg.zone}",
            f"--project={cfg.project_id}",
            "--quiet",
            "--",
            "-N",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ServerAliveInterval=30",
            "-L",
            f"127.0.0.1:{cfg.local_port}:127.0.0.1:{cfg.remote_port}",
        ]
        self._tunnel_proc = self._popen(ssh_cmd)
        self.session_started_at = time.monotonic()
        self.save({"mode": "gcp"})
        if engine is not None and hasattr(engine, "reconfigure"):
            engine.reconfigure(f"http://127.0.0.1:{cfg.local_port}", is_remote=True)
        return {
            "ok": True,
            "mode": "gcp",
            "tunnel_active": self.tunnel_alive(),
            "comfy_url": f"http://127.0.0.1:{cfg.local_port}",
        }

    def stop_vm_and_tunnel(self, engine: Any, local_url: str) -> dict[str, Any]:
        self.close_tunnel()
        self.session_started_at = None
        gcloud = self.gcloud_path()
        stopped = False
        detail = ""
        if gcloud:
            cfg = self.config
            stop_cmd = [
                gcloud,
                "compute",
                "instances",
                "stop",
                cfg.instance_name,
                f"--zone={cfg.zone}",
                f"--project={cfg.project_id}",
                "--async",
                "--quiet",
            ]
            proc = self._run(stop_cmd)
            stopped = proc.returncode == 0
            if not stopped:
                detail = (proc.stderr or proc.stdout or "").strip()[:300]
        if engine is not None and hasattr(engine, "reconfigure"):
            engine.reconfigure(local_url, is_remote=False)
        return {
            "ok": True,
            "mode": self.config.mode,
            "vm_stopped": stopped,
            "detail": detail,
            "comfy_url": local_url,
        }

    def apply_mode(
        self,
        mode: str,
        engine: Any,
        local_url: str,
        *,
        remote_url: str | None = None,
        remote_auth: str | None = None,
    ) -> dict[str, Any]:
        updates: dict[str, Any] = {"mode": mode}
        if remote_url is not None:
            updates["remote_url"] = remote_url
        if remote_auth is not None:
            updates["remote_auth"] = remote_auth
        cfg = self.save(updates)
        if cfg.mode == "local":
            self.close_tunnel()
            if engine is not None and hasattr(engine, "reconfigure"):
                engine.reconfigure(local_url, is_remote=False)
            target = local_url
        elif cfg.mode == "gcp":
            target = f"http://127.0.0.1:{cfg.local_port}"
            if engine is not None and hasattr(engine, "reconfigure"):
                engine.reconfigure(target, is_remote=True)
        else:
            if not cfg.remote_url.startswith(("http://", "https://")):
                raise ValueError("remote_url debe empezar por http:// o https://")
            target = cfg.remote_url.rstrip("/")
            if engine is not None and hasattr(engine, "reconfigure"):
                engine.reconfigure(target, is_remote=True, auth_header=cfg.remote_auth)
        return {"ok": True, "mode": cfg.mode, "comfy_url": target}

    def configured_gpu_spec(self) -> dict[str, Any]:
        mode = self.config.mode
        if mode == "gcp":
            mt = str(self.config.machine_type or "")
            if mt == "n1-standard-4-t4":
                return {"provider": "gcp", "name": "NVIDIA T4", "vram_gb": 16.0}
            if mt == "a2-highgpu-1g":
                return {"provider": "gcp", "name": "NVIDIA A100 40GB", "vram_gb": 40.0}
            if mt == "a2-ultragpu-1g":
                return {"provider": "gcp", "name": "NVIDIA A100 80GB", "vram_gb": 80.0}
            return {"provider": "gcp", "name": "NVIDIA L4", "vram_gb": 24.0}
        if mode == "runpod":
            gpu = str(self.config.runpod_gpu_type or "NVIDIA GeForce RTX 4090").strip()
            upper = gpu.upper()
            vram = 48.0 if "L40S" in upper else 24.0
            return {"provider": "runpod", "name": gpu or "NVIDIA GeForce RTX 4090", "vram_gb": vram}
        if mode == "remote":
            return {"provider": "remote", "name": "GPU Remota", "vram_gb": None}
        return {"provider": "local", "name": "GPU Local", "vram_gb": None}

    def start_local_engine(self, app_root: Path, engine: Any, local_url: str) -> dict[str, Any]:
        root = Path(app_root)
        main_py = root / "ComfyUI" / "main.py"
        if not main_py.is_file():
            raise RuntimeError("ComfyUI local no esta instalado. Ejecuta install.sh --with-engine o usa GPU en la nube.")
        if sys.platform == "win32":
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(root / "scripts" / "start_engine.ps1"),
            ]
        else:
            cmd = ["bash", str(root / "start_engine.sh")]
        proc = self._run(cmd)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "error al iniciar ComfyUI local").strip()
            raise RuntimeError(f"No se pudo iniciar motor local: {detail[:300]}")
        self.close_tunnel()
        self.save({"mode": "local"})
        if engine is not None and hasattr(engine, "reconfigure"):
            engine.reconfigure(local_url, is_remote=False)
        return {
            "ok": True,
            "mode": "local",
            "comfy_url": local_url,
            "message": "Motor local iniciando...",
        }

    def stop_local_engine(self, app_root: Path) -> dict[str, Any]:
        root = Path(app_root)
        if sys.platform == "win32":
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(root / "scripts" / "stop_engine.ps1"),
            ]
        else:
            cmd = ["bash", str(root / "stop_engine.sh")]
        proc = self._run(cmd)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "error al detener ComfyUI local").strip()
            raise RuntimeError(f"No se pudo detener motor local: {detail[:300]}")
        return {"ok": True, "stopped": True}

    def ensure_engine_ready(
        self,
        engine: Any,
        *,
        auto_wake_idle_min: int = 5,
        wait_s: float = 45.0,
        app_root: Path | None = None,
        local_url: str | None = None,
    ) -> dict[str, Any]:
        if extract_gpu_summary(engine).get("online"):
            return {"ok": True, "woke": False, "idle_min": self.config.idle_shutdown_min}
        if self.config.mode == "local":
            root = Path(app_root) if app_root is not None else Path(__file__).resolve().parents[1]
            if not (root / "ComfyUI" / "main.py").is_file():
                return {"ok": True, "woke": False, "idle_min": self.config.idle_shutdown_min}
            target_url = local_url or str(getattr(engine, "base_url", f"http://127.0.0.1:{self.config.local_port}"))
            self.start_local_engine(root, engine, target_url)
            deadline = time.monotonic() + max(0.0, float(wait_s))
            while True:
                if extract_gpu_summary(engine).get("online"):
                    return {
                        "ok": True,
                        "woke": True,
                        "idle_min": 0,
                        "message": "Motor local activado automáticamente",
                    }
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                time.sleep(min(1.5, rem))
            raise RuntimeError("El motor local ComfyUI arrancó, pero aún no responde. Reintenta en unos segundos.")
        if self.config.mode == "gcp":
            self.start_vm_and_tunnel(engine)
            deadline = time.monotonic() + max(0.0, float(wait_s))
            while True:
                if extract_gpu_summary(engine).get("online"):
                    return {
                        "ok": True,
                        "woke": True,
                        "idle_min": auto_wake_idle_min,
                        "message": f"GPU Nube activada automáticamente (auto-apagado de seguridad en {auto_wake_idle_min} min)",
                    }
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                time.sleep(min(2.0, rem))
            raise RuntimeError("La VM GCP arrancó, pero ComfyUI aún no responde tras esperar. Reintenta en unos segundos.")
        raise RuntimeError(f"El motor {self.config.mode} no esta conectado")

    def session_metrics(self) -> dict[str, Any]:
        rate = _HOURLY_RATES_USD.get(
            (self.config.machine_type, self.config.provisioning_model), 0.36
        )
        if self.session_started_at is None:
            return {"elapsed_min": 0.0, "estimated_usd": 0.0, "hourly_rate_usd": rate}
        elapsed_s = max(0.0, time.monotonic() - self.session_started_at)
        elapsed_min = round(elapsed_s / 60.0, 1)
        est = round((elapsed_s / 3600.0) * rate, 4)
        return {"elapsed_min": elapsed_min, "estimated_usd": est, "hourly_rate_usd": rate}


def extract_gpu_summary(engine: Any) -> dict[str, Any]:
    """Consulta /system_stats y extrae nombre de GPU y VRAM total/libre en GB."""
    if engine is None:
        return {"online": False, "gpu": None}
    try:
        stats = engine.system_stats()
    except Exception as exc:
        return {"online": False, "gpu": None, "error": str(exc)[:180]}
    devices = stats.get("devices") if isinstance(stats, dict) else None
    if isinstance(devices, list) and devices:
        dev = devices[0] if isinstance(devices[0], dict) else {}
        vram_total = round(float(dev.get("vram_total") or 0) / (1024**3), 1)
        vram_free = round(float(dev.get("vram_free") or 0) / (1024**3), 1)
        return {
            "online": True,
            "gpu": {
                "name": str(dev.get("name") or "GPU"),
                "vram_total_gb": vram_total,
                "vram_free_gb": vram_free,
            },
        }
    return {"online": True, "gpu": None}
