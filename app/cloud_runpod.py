"""Conector ligero de RunPod (REST v1 + GraphQL) para GPU remota en WaifuStudio (T30-02)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

RUNPOD_REST_BASE = "https://rest.runpod.io/v1"
RUNPOD_GQL_URL = "https://api.runpod.io/graphql"
RUNPOD_REFERRAL_URL = "https://runpod.io?ref=uej2wj1l"
VAST_REFERRAL_URL = "https://cloud.vast.ai/?ref_id=919189"

DEFAULT_RUNPOD_IMAGE = "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04"
DEFAULT_RUNPOD_GPU = "NVIDIA GeForce RTX 4090"

HttpFn = Callable[[str, str, bytes | None, dict[str, str], float], tuple[int, bytes]]


def _default_http(
    method: str,
    url: str,
    body: bytes | None,
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:
        raise RuntimeError(f"Error de red RunPod ({method} {url}): {exc}") from exc


def runpod_proxy_url(pod_id: str, port: int = 8188) -> str:
    return f"https://{pod_id.strip()}-{int(port)}.proxy.runpod.net"


class RunPodClient:
    """Cliente minimo sin dependencias externas para gestionar Pods de ComfyUI en RunPod."""

    def __init__(self, api_key: str, *, http_fn: HttpFn | None = None, timeout_s: float = 30.0) -> None:
        self.api_key = str(api_key or "").strip()
        if not self.api_key:
            raise ValueError("RUNPOD API Key vacia")
        self._http = http_fn if http_fn is not None else _default_http
        self.timeout_s = float(timeout_s)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "WaifuStudio/3.0",
        }

    def _rest(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        status, raw = self._http(method, RUNPOD_REST_BASE + path, body, self._headers(), self.timeout_s)
        if not (200 <= status < 300):
            text = raw[:300].decode("utf-8", "replace")
            raise RuntimeError(f"RunPod HTTP {status}: {text}")
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8", "replace"))

    def balance_usd(self) -> float | None:
        query = {"query": "{ myself { clientBalance } }"}
        body = json.dumps(query).encode("utf-8")
        status, raw = self._http("POST", RUNPOD_GQL_URL, body, self._headers(), self.timeout_s)
        if not (200 <= status < 300):
            return None
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
            val = (data.get("data") or {}).get("myself", {}).get("clientBalance")
            return round(float(val), 2) if val is not None else None
        except Exception:
            return None

    def list_pods(self) -> list[dict[str, Any]]:
        data = self._rest("GET", "/pods")
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("pods"), list):
            return data["pods"]
        return []

    def validate(self) -> dict[str, Any]:
        pods = self.list_pods()
        bal = self.balance_usd()
        summary = [
            {
                "id": str(p.get("id") or ""),
                "name": str(p.get("name") or ""),
                "desiredStatus": str(p.get("desiredStatus") or ""),
                "gpuType": str((p.get("machine") or {}).get("gpuTypeId") or p.get("gpuTypeId") or ""),
                "proxy_url": runpod_proxy_url(str(p.get("id") or "")) if p.get("id") else "",
            }
            for p in pods
            if isinstance(p, dict)
        ]
        return {"ok": True, "balance_usd": bal, "pods": summary}

    def create_pod(
        self,
        *,
        name: str = "waifu-comfyui",
        gpu_type: str = DEFAULT_RUNPOD_GPU,
        image: str = DEFAULT_RUNPOD_IMAGE,
        volume_gb: int = 100,
        container_disk_gb: int = 40,
        port: int = 8188,
    ) -> dict[str, Any]:
        payload = {
            "name": name,
            "imageName": image,
            "gpuTypeIds": [gpu_type],
            "gpuCount": 1,
            "cloudType": "COMMUNITY",
            "volumeInGb": int(volume_gb),
            "containerDiskInGb": int(container_disk_gb),
            "ports": [f"{int(port)}/http"],
            "volumeMountPath": "/workspace",
        }
        data = self._rest("POST", "/pods", payload)
        pod_id = str(data.get("id") or "")
        if not pod_id:
            raise RuntimeError(f"RunPod no devolvio id de Pod: {data!r}")
        return {
            "ok": True,
            "pod_id": pod_id,
            "proxy_url": runpod_proxy_url(pod_id, port),
            "raw": data,
        }

    def start_pod(self, pod_id: str, *, port: int = 8188) -> dict[str, Any]:
        pid = pod_id.strip()
        if not pid:
            raise ValueError("pod_id vacio")
        self._rest("POST", f"/pods/{pid}/start")
        return {"ok": True, "pod_id": pid, "proxy_url": runpod_proxy_url(pid, port)}

    def stop_pod(self, pod_id: str) -> dict[str, Any]:
        pid = pod_id.strip()
        if not pid:
            raise ValueError("pod_id vacio")
        self._rest("POST", f"/pods/{pid}/stop")
        return {"ok": True, "pod_id": pid, "stopped": True}
