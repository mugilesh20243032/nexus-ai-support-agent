"""Device adapters and the registry that picks one per device.

SimulatedDeviceAdapter  virtual state, the only adapter that can remediate (source "simulated")
HostProbeAdapter        real read-only Windows/Linux diagnostics through tools/host_probe (source "real")
ContainerLinuxAdapter   real read-only Linux diagnostics of the container this code runs in (source "real")
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from . import realdiag, simulator
from .base import DeviceError, DeviceOffline, NotSupported

REAL_REMEDIATION_DISABLED = (
    "Real device remediation is disabled. Only simulated devices can be changed; real devices are "
    "read-only until a separately authorized endpoint agent exists."
)


class SimulatedDeviceAdapter:
    source, can_remediate = "simulated", True

    async def get_inventory(self, device: Any) -> dict:
        return simulator.read(device, "inventory")

    async def get_health(self, device: Any) -> dict:
        return simulator.read(device, "health")

    async def get_network_status(self, device: Any) -> dict:
        return simulator.read(device, "network")

    async def get_processes(self, device: Any) -> list[dict]:
        return simulator.read(device, "processes")

    async def execute_diagnostic(self, device: Any, diagnostic_id: str, params: dict | None = None) -> Any:
        data = simulator.read(device, diagnostic_id)
        if diagnostic_id == "services" and params and params.get("names"):
            return {n: data.get(n, "not_installed") for n in params["names"]}
        return data

    async def execute_remediation(self, device: Any, action_id: str, params: dict) -> dict:
        return simulator.remediate(device, action_id, params)

    async def verify_action(self, device: Any, action_id: str, params: dict) -> list[dict]:
        from .actions import CATALOG

        return [simulator.check(device, c, params) for c in CATALOG[action_id].expected]


class _ReadOnly:
    source, can_remediate = "real", False

    async def _get(self, device: Any, section: str, params: dict | None = None) -> Any:
        raise NotImplementedError

    async def get_inventory(self, device: Any) -> dict:
        return await self._get(device, "inventory")

    async def get_health(self, device: Any) -> dict:
        return await self._get(device, "health")

    async def get_network_status(self, device: Any) -> dict:
        return await self._get(device, "network")

    async def get_processes(self, device: Any) -> list[dict]:
        return await self._get(device, "processes")

    async def execute_diagnostic(self, device: Any, diagnostic_id: str, params: dict | None = None) -> Any:
        return await self._get(device, diagnostic_id, params)

    async def execute_remediation(self, device: Any, action_id: str, params: dict) -> dict:
        raise NotSupported(REAL_REMEDIATION_DISABLED)

    async def verify_action(self, device: Any, action_id: str, params: dict) -> list[dict]:
        raise NotSupported(REAL_REMEDIATION_DISABLED)


class ContainerLinuxAdapter(_ReadOnly):
    async def _get(self, device: Any, section: str, params: dict | None = None) -> Any:
        try:
            return await asyncio.to_thread(realdiag.collect, section, (params or {}).get("names"))
        except KeyError:
            raise NotSupported(f"Unknown diagnostic {section!r}") from None


class HostProbeAdapter(_ReadOnly):
    def __init__(self, url: str | None, token: str | None, timeout_s: float = 8.0):
        self.url, self.token, self.timeout_s = (url or "").rstrip("/"), token, timeout_s

    async def _get(self, device: Any, section: str, params: dict | None = None) -> Any:
        if not self.url:
            raise DeviceError("probe_not_configured", "The host probe is not configured (HOST_PROBE_URL)", 503)
        q = {"names": ",".join(params["names"])} if params and params.get("names") else None
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as c:
                r = await c.get(f"{self.url}/v1/{section}", params=q, headers={"X-Probe-Token": self.token or ""})
        except httpx.HTTPError:
            raise DeviceOffline(device.hostname) from None
        if r.status_code == 401:
            raise DeviceError("probe_unauthorized", "The host probe rejected the token", 502)
        if r.status_code == 404:
            raise NotSupported(f"Unknown diagnostic {section!r}")
        if r.status_code != 200:
            raise DeviceError("probe_failed", f"The host probe returned {r.status_code}", 502)
        return r.json()["data"]


class Registry:
    def __init__(self, probe_url: str | None = None, probe_token: str | None = None, probe_timeout_s: float = 8.0):
        self.adapters: dict[str, Any] = {
            "simulated": SimulatedDeviceAdapter(),
            "container": ContainerLinuxAdapter(),
            "host_probe": HostProbeAdapter(probe_url, probe_token, probe_timeout_s),
        }

    def for_device(self, device: Any):
        try:
            return self.adapters[device.environment]
        except KeyError:
            raise NotSupported(f"No adapter for environment {device.environment!r}") from None
