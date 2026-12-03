"""Device adapter contract. Every adapter returns the same normalized shapes, so the diagnostic agents don't care whether a
device is simulated or real. Only the simulated adapter can change anything."""

from __future__ import annotations

from typing import Any, Protocol

from ..shared.errors import AppError

# normalized snapshot sections (all values optional: an adapter reports None for what it cannot see)
#   inventory: {hostname, os_type, os_version, model, cpu_cores, memory_total_mb, disk_total_gb}
#   health:    {cpu, memory, disk, battery, uptime_hours}                                     (percentages)
#   processes: [{name, cpu, memory_mb, status, responding}]                                    (top by memory)
#   network:   {interface_up, gateway_reachable, dns_ok, dns_servers, vpn_connected, vpn_error, wifi_signal_dbm, latency_ms}
#   services:  {name: running|stopped|unknown}
#   disk:      {usage, free_gb, temp_files_gb}
#   security:  {av_enabled, definitions_age_days, firewall_enabled, suspicious_processes}
#   updates:   {pending, reboot_required}
DIAGNOSTICS = ("inventory", "health", "processes", "network", "dns", "services", "disk", "security", "updates")


class DeviceError(AppError):
    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(code, message, status)


class DeviceOffline(DeviceError):
    def __init__(self, hostname: str):
        super().__init__("device_offline", f"Device {hostname} is offline or unreachable", 503)


class NotSupported(DeviceError):
    def __init__(self, message: str):
        super().__init__("not_supported", message, 403)


class DeviceAdapter(Protocol):
    source: str  # "simulated" | "real"
    can_remediate: bool

    async def get_inventory(self, device: Any) -> dict: ...
    async def get_health(self, device: Any) -> dict: ...
    async def get_network_status(self, device: Any) -> dict: ...
    async def get_processes(self, device: Any) -> list[dict]: ...
    async def execute_diagnostic(self, device: Any, diagnostic_id: str, params: dict | None = None) -> Any: ...
    async def execute_remediation(self, device: Any, action_id: str, params: dict) -> dict: ...
    async def verify_action(self, device: Any, action_id: str, params: dict) -> list[dict]: ...
