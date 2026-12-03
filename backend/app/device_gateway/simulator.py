"""Simulated devices: a virtual machine state stored in devices.state, changed only by allowlisted actions.

Faults (in state["faults"]) explain the symptoms; an action fixes a fault only when it really addresses it (reconnecting a VPN
does not fix an expired certificate), so verification can genuinely fail. Everything returned is marked source="simulated".
"""

from __future__ import annotations

import copy
from typing import Any

from .base import DeviceError, DeviceOffline, NotSupported

WIN_SERVICES = {"Spooler": "running", "Dnscache": "running", "wuauserv": "running", "WinDefend": "running", "AudioSrv": "running"}
LINUX_SERVICES = {"cups": "running", "systemd-resolved": "running", "NetworkManager": "running", "clamav-daemon": "running", "pipewire": "running"}
ALLOWED_SERVICES = set(WIN_SERVICES) | set(LINUX_SERVICES)
APPS = ("Teams", "Outlook", "Chrome", "Excel", "Slack", "Zoom")

PROFILES: dict[str, list[str]] = {
    "healthy": [],
    "demo_slow_vpn": ["memory_leak:Teams", "vpn_certificate_expired"],  # the blueprint's end-to-end scenario
    "memory_leak": ["memory_leak:Chrome"],
    "high_cpu": ["high_cpu:Excel"],
    "app_crash": ["app_crash:Outlook"],
    "disk_full": ["disk_full"],
    "dns_broken": ["dns_misconfigured"],
    "vpn_dropped": ["vpn_disconnected"],
    "vpn_cert": ["vpn_certificate_expired"],
    "printer_service": ["service_stopped:Spooler"],
    "weak_wifi": ["weak_wifi"],
    "updates_pending": ["updates_pending"],
    "malware": ["malware_indicator"],
    "protection_off": ["protection_disabled"],
    "offline": ["offline"],
}


def base_state(os_type: str) -> dict[str, Any]:
    win = os_type == "windows"
    return {
        "simulated": True,
        "cpu": 14.0,
        "memory": 46.0,
        "disk": 58.0,
        "battery": 82.0,
        "uptime_hours": 31.0,
        "cpu_cores": 8,
        "memory_total_mb": 16384,
        "disk_total_gb": 512,
        "temp_files_gb": 2.4,
        "apps": {
            a: {"status": "running", "memory_mb": m, "cpu": c, "responding": True}
            for a, m, c in [("Teams", 620, 3.0), ("Outlook", 410, 1.0), ("Chrome", 900, 4.0), ("Excel", 180, 0.5)]
        },
        "services": dict(WIN_SERVICES if win else LINUX_SERVICES),
        "network": {
            "interface_up": True,
            "gateway_reachable": True,
            "dns_ok": True,
            "dns_servers": ["10.0.0.53", "10.0.0.54"],
            "vpn_connected": True,
            "vpn_error": None,
            "wifi_signal_dbm": -54,
            "latency_ms": 22,
        },
        "security": {"av_enabled": True, "definitions_age_days": 1, "firewall_enabled": True, "suspicious_processes": []},
        "updates": {"pending": 0, "reboot_required": False},
        "faults": [],
    }


def apply_fault(st: dict[str, Any], fault: str) -> None:
    kind, _, arg = fault.partition(":")
    st["faults"].append(fault)
    if kind == "memory_leak":
        st["apps"].setdefault(arg, {"status": "running", "memory_mb": 300, "cpu": 1.0, "responding": True})
        st["apps"][arg].update(memory_mb=7400, cpu=38.0, responding=False)
        st["memory"], st["cpu"] = 94.0, 71.0
    elif kind == "high_cpu":
        st["apps"].setdefault(arg, {"status": "running", "memory_mb": 300, "cpu": 1.0, "responding": True})
        st["apps"][arg].update(cpu=88.0, responding=False)
        st["cpu"] = 97.0
    elif kind == "app_crash":
        st["apps"].setdefault(arg, {"status": "running", "memory_mb": 0, "cpu": 0.0, "responding": True})
        st["apps"][arg].update(status="crashed", memory_mb=0, cpu=0.0, responding=False, crash_count=4)
    elif kind == "disk_full":
        st["disk"], st["temp_files_gb"] = 96.0, 74.0
    elif kind == "dns_misconfigured":
        st["network"].update(dns_ok=False, dns_servers=["192.168.99.1"])
    elif kind == "vpn_disconnected":
        st["network"].update(vpn_connected=False, vpn_error="session dropped after network change")
    elif kind == "vpn_certificate_expired":
        st["network"].update(vpn_connected=False, vpn_error="TLS handshake failed: client certificate expired")
    elif kind == "service_stopped":
        st["services"][arg] = "stopped"
    elif kind == "weak_wifi":
        st["network"].update(wifi_signal_dbm=-86, latency_ms=340)
    elif kind == "updates_pending":
        st["updates"] = {"pending": 14, "reboot_required": True}
        st["uptime_hours"] = 912.0
    elif kind == "malware_indicator":
        st["security"]["suspicious_processes"] = ["xmrig-helper.exe"]
        st["cpu"] = 89.0
    elif kind == "protection_disabled":
        st["security"].update(av_enabled=False, definitions_age_days=63)
    elif kind == "offline":
        st["offline"] = True
    else:
        raise ValueError(f"unknown fault {fault}")


def new_state(os_type: str, profile: str | None = None, faults: list[str] | None = None) -> dict[str, Any]:
    if profile and profile not in PROFILES:
        raise DeviceError("unknown_profile", f"Unknown simulated profile {profile!r}. Known: {', '.join(PROFILES)}", 422)
    st = base_state(os_type)
    for f in [*(PROFILES.get(profile or "healthy", [])), *(faults or [])]:
        apply_fault(st, f)
    return st


def _recompute(st: dict[str, Any]) -> None:
    """Device-level numbers follow from the remaining faults (deterministic, so verification is reproducible)."""
    kinds = [f.partition(":")[0] for f in st["faults"]]
    st["memory"] = 94.0 if "memory_leak" in kinds else 46.0
    st["cpu"] = 97.0 if "high_cpu" in kinds else 89.0 if "malware_indicator" in kinds else 71.0 if "memory_leak" in kinds else 14.0


# ---------------------------------------------------------------- reads (normalized)
def _check_online(device: Any) -> dict[str, Any]:
    st = device.state or {}
    if st.get("offline") or device.status == "offline":
        raise DeviceOffline(device.hostname)
    return st


def read(device: Any, section: str) -> Any:
    st = _check_online(device)
    if section == "inventory":
        return {
            "hostname": device.hostname,
            "os_type": device.os_type,
            "os_version": device.os_version,
            "model": device.model,
            "cpu_cores": st["cpu_cores"],
            "memory_total_mb": st["memory_total_mb"],
            "disk_total_gb": st["disk_total_gb"],
        }
    if section == "health":
        return {k: st[k] for k in ("cpu", "memory", "disk", "battery", "uptime_hours")}
    if section == "processes":
        procs = [
            {
                "name": f"{a}.exe" if device.os_type == "windows" else a.lower(),
                "app": a,
                "cpu": v["cpu"],
                "memory_mb": v["memory_mb"],
                "status": v["status"],
                "responding": v["responding"],
                **({"crash_count": v["crash_count"]} if v.get("crash_count") else {}),
            }
            for a, v in st["apps"].items()
        ]
        procs += [
            {"name": p, "app": None, "cpu": 52.0, "memory_mb": 300, "status": "running", "responding": True}
            for p in st["security"]["suspicious_processes"]
        ]
        return sorted(procs, key=lambda p: -p["memory_mb"])
    if section in ("network", "dns"):
        return copy.deepcopy(st["network"])
    if section == "services":
        return dict(st["services"])
    if section == "disk":
        free = round(st["disk_total_gb"] * (100 - st["disk"]) / 100, 1)
        return {"usage": st["disk"], "free_gb": free, "temp_files_gb": st["temp_files_gb"]}
    if section == "security":
        return copy.deepcopy(st["security"])
    if section == "updates":
        return dict(st["updates"])
    raise NotSupported(f"Unknown diagnostic {section!r}")


# ---------------------------------------------------------------- verification checks
def check(device: Any, name: str, params: dict) -> dict[str, Any]:
    st = _check_online(device)
    app, svc = params.get("app"), params.get("service")
    table = {
        "disk_below_85": (st["disk"], "< 85", st["disk"] < 85),
        "vpn_connected": (st["network"]["vpn_connected"], True, st["network"]["vpn_connected"] is True),
        "dns_ok": (st["network"]["dns_ok"], True, st["network"]["dns_ok"] is True),
        "memory_below_85": (st["memory"], "< 85", st["memory"] < 85),
        "app_responding": ((st["apps"].get(app) or {}).get("responding"), True, bool((st["apps"].get(app) or {}).get("responding"))),
        "service_running": (st["services"].get(svc), "running", st["services"].get(svc) == "running"),
        "cpu_below_85": (st["cpu"], "< 85", st["cpu"] < 85),
        "updates_installed": (st["updates"]["pending"], 0, st["updates"]["pending"] == 0),
        "no_suspicious_processes": (st["security"]["suspicious_processes"], [], not st["security"]["suspicious_processes"]),
        "protection_enabled": (st["security"]["av_enabled"], True, st["security"]["av_enabled"] is True),
        "wifi_ok": (st["network"]["wifi_signal_dbm"], "> -75", st["network"]["wifi_signal_dbm"] > -75),
    }
    if name not in table:
        raise NotSupported(f"Unknown verification check {name!r}")
    actual, expected, passed = table[name]
    return {"check": name, "expected": expected, "actual": actual, "passed": passed, "source": "simulated"}


def snapshot(device: Any) -> dict[str, Any]:
    st = device.state or {}
    return {
        k: copy.deepcopy(st.get(k))
        for k in ("cpu", "memory", "disk", "temp_files_gb", "apps", "services", "network", "security", "updates", "faults")
    }


# ---------------------------------------------------------------- remediation (state changes)
def remediate(device: Any, action_id: str, params: dict) -> dict[str, Any]:
    """Apply an allowlisted action to the virtual state. Returns the new state and a description. Caller persists device.state."""
    st = copy.deepcopy(_check_online(device))
    note: str
    if action_id == "clear_simulated_temp_files":
        freed = st["temp_files_gb"]
        st["disk"] = round(max(35.0, st["disk"] - freed / st["disk_total_gb"] * 100), 1)
        st["temp_files_gb"] = 0.2
        st["faults"] = [f for f in st["faults"] if f != "disk_full"]
        note = f"Removed {freed} GB of temporary files"
    elif action_id == "restart_simulated_app":
        app = params.get("app")
        if app not in st["apps"]:
            raise DeviceError("unknown_app", f"Application {app!r} is not installed on {device.hostname}", 422)
        st["apps"][app].update(status="running", memory_mb=380, cpu=2.0, responding=True)
        st["apps"][app].pop("crash_count", None)
        st["faults"] = [f for f in st["faults"] if f not in (f"memory_leak:{app}", f"high_cpu:{app}", f"app_crash:{app}")]
        _recompute(st)
        note = f"Restarted {app}"
    elif action_id == "restart_simulated_service":
        svc = params.get("service")
        if svc not in st["services"] or svc not in ALLOWED_SERVICES:
            raise DeviceError("unknown_service", f"Service {svc!r} is not on the allowlist for {device.hostname}", 422)
        st["services"][svc] = "running"
        st["faults"] = [f for f in st["faults"] if f != f"service_stopped:{svc}"]
        note = f"Restarted service {svc}"
    elif action_id == "repair_simulated_dns":
        st["network"].update(dns_ok=True, dns_servers=["10.0.0.53", "10.0.0.54"])
        st["faults"] = [f for f in st["faults"] if f != "dns_misconfigured"]
        note = "Flushed the DNS cache and restored the organization's DNS servers"
    elif action_id == "reconnect_simulated_vpn":
        if "vpn_certificate_expired" in st["faults"]:
            note = "Reconnect attempted; the tunnel was refused again (client certificate expired)"
        else:
            st["network"].update(vpn_connected=True, vpn_error=None)
            st["faults"] = [f for f in st["faults"] if f != "vpn_disconnected"]
            note = "VPN tunnel re-established"
    else:
        raise NotSupported(f"Action {action_id!r} cannot run on a simulated device")
    return {"state": st, "note": note}


# engineer fixes used by the technician simulator (playbook steps): what a human would do, applied to the virtual device
ENGINEER_FIXES: dict[str, tuple[str, ...]] = {
    "renew_vpn_certificate": ("vpn_certificate_expired", "vpn_disconnected"),
    "quarantine_and_scan": ("malware_indicator",),
    "re_enable_protection": ("protection_disabled",),
    "install_os_updates": ("updates_pending",),
    "replace_wifi_adapter_driver": ("weak_wifi",),
    "repair_dns_settings": ("dns_misconfigured",),
    "reimage_application": ("app_crash", "memory_leak", "high_cpu"),
    "free_disk_space": ("disk_full",),
    "restart_service": ("service_stopped",),
}


def engineer_fix(device: Any, fix_id: str) -> dict[str, Any]:
    if fix_id not in ENGINEER_FIXES:
        raise NotSupported(f"Unknown engineer fix {fix_id!r}")
    st = copy.deepcopy(_check_online(device))
    kinds = ENGINEER_FIXES[fix_id]
    removed = [f for f in st["faults"] if f.partition(":")[0] in kinds]
    clean = base_state(device.os_type)
    for f in removed:
        kind, _, arg = f.partition(":")
        if kind in ("vpn_certificate_expired", "vpn_disconnected"):
            st["network"].update(vpn_connected=True, vpn_error=None)
        elif kind == "malware_indicator":
            st["security"]["suspicious_processes"] = []
        elif kind == "protection_disabled":
            st["security"].update(av_enabled=True, definitions_age_days=0)
        elif kind == "updates_pending":
            st["updates"], st["uptime_hours"] = {"pending": 0, "reboot_required": False}, 0.2
        elif kind == "weak_wifi":
            st["network"].update(wifi_signal_dbm=-52, latency_ms=21)
        elif kind == "dns_misconfigured":
            st["network"].update(dns_ok=True, dns_servers=clean["network"]["dns_servers"])
        elif kind in ("app_crash", "memory_leak", "high_cpu") and arg in st["apps"]:
            st["apps"][arg] = {"status": "running", "memory_mb": 380, "cpu": 2.0, "responding": True}
        elif kind == "disk_full":
            st["disk"], st["temp_files_gb"] = 61.0, 0.2
        elif kind == "service_stopped":
            st["services"][arg] = "running"
    st["faults"] = [f for f in st["faults"] if f not in removed]
    _recompute(st)
    return {"state": st, "removed": removed}
