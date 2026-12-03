"""Real, read-only diagnostics with psutil and the standard library. No shell, no writes, no arguments from callers except
service names checked against a strict pattern. What cannot be measured without elevated rights or a shell is reported as
None ("unknown"), never guessed.

Used by the Linux container adapter in the API image and by tools/host_probe/nexus_probe.py on a Windows or Linux host,
so both report exactly the same shapes. This module must not import anything from the app package.
"""

from __future__ import annotations

import platform
import re
import socket
import time
from collections.abc import Callable
from typing import Any

import psutil

VPN_IFACE = re.compile(r"(vpn|tun\d|tap\d|wg\d|ppp\d|utun|globalprotect|forti|anyconnect|cisco|zscaler|wireguard|openvpn)", re.I)
SERVICE_NAME = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
DNS_NAMES = ("example.com", "pypi.org")
REACH = (("1.1.1.1", 443), ("8.8.8.8", 53))


def inventory() -> dict[str, Any]:
    vm, disk = psutil.virtual_memory(), psutil.disk_usage(_root())
    return {
        "hostname": socket.gethostname(),
        "os_type": platform.system().lower(),
        "os_version": f"{platform.system()} {platform.release()} ({platform.version()})"[:80],
        "model": platform.machine(),
        "cpu_cores": psutil.cpu_count(logical=True),
        "memory_total_mb": round(vm.total / 2**20),
        "disk_total_gb": round(disk.total / 2**30),
    }


def _root() -> str:
    return "C:\\" if platform.system() == "Windows" else "/"


def health() -> dict[str, Any]:
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    return {
        "cpu": psutil.cpu_percent(interval=0.5),
        "memory": psutil.virtual_memory().percent,
        "disk": psutil.disk_usage(_root()).percent,
        "battery": round(bat.percent, 1) if bat else None,
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
    }


def processes(limit: int = 12) -> list[dict[str, Any]]:
    rows = []
    for p in psutil.process_iter(["name", "memory_info", "status"]):
        try:
            mem = p.info["memory_info"].rss if p.info["memory_info"] else 0
            rows.append(
                {
                    "name": (p.info["name"] or "?")[:60],
                    "app": None,
                    "memory_mb": round(mem / 2**20),
                    "status": p.info["status"],
                    "cpu": None,
                    "responding": None,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    rows.sort(key=lambda r: -r["memory_mb"])
    return rows[:limit]


def _tcp(host: str, port: int, timeout: float = 2.0) -> tuple[bool, float | None]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000, 1)
    except OSError:
        return False, None


def network() -> dict[str, Any]:
    stats = psutil.net_if_stats()
    up = [n for n, s in stats.items() if s.isup and not n.lower().startswith(("lo", "loopback"))]
    vpn = [n for n in up if VPN_IFACE.search(n)]
    dns_ok = True
    for name in DNS_NAMES:
        try:
            socket.getaddrinfo(name, 443)
        except OSError:
            dns_ok = False
            break
    reach = [_tcp(h, p) for h, p in REACH]
    latency = next((ms for ok, ms in reach if ok), None)
    return {
        "interface_up": bool(up),
        "interfaces_up": up[:8],
        "gateway_reachable": None,  # needs a shell or raw sockets: not measured
        "internet_reachable": any(ok for ok, _ in reach),
        "dns_ok": dns_ok,
        "dns_servers": None,
        "vpn_connected": True if vpn else None,
        "vpn_interfaces": vpn,
        "vpn_error": None,
        "wifi_signal_dbm": None,
        "latency_ms": latency,
    }


def services(names: list[str] | None = None) -> dict[str, str]:
    names = [n for n in (names or []) if SERVICE_NAME.match(n)][:10]
    out: dict[str, str] = {}
    if platform.system() == "Windows":
        for n in names:
            try:
                out[n] = psutil.win_service_get(n).status()  # type: ignore[attr-defined]
            except Exception:
                out[n] = "unknown"
    else:
        running = {(p.info["name"] or "") for p in psutil.process_iter(["name"])}
        for n in names:
            out[n] = "running" if n in running else "unknown"
    return out


def disk() -> dict[str, Any]:
    d = psutil.disk_usage(_root())
    return {"usage": d.percent, "free_gb": round(d.free / 2**30, 1), "temp_files_gb": None}


SECTIONS: dict[str, Callable[[], Any]] = {
    "inventory": inventory,
    "health": health,
    "processes": processes,
    "network": network,
    "dns": network,
    "disk": disk,
    "security": lambda: None,
    "updates": lambda: None,
}


def collect(section: str, service_names: list[str] | None = None) -> Any:
    if section == "services":
        return services(service_names)
    if section not in SECTIONS:
        raise KeyError(section)
    return SECTIONS[section]()
