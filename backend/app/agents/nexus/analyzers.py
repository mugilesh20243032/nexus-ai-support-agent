"""Specialist diagnostic agents (device, network, OS, security) as deterministic analyzers.

An LLM adds nothing to "disk is 96% full": thresholds over measured values do it reproducibly. Each finding carries the
measured evidence and the issue codes it can support. The root-cause step may only name an issue that one of its cited findings
supports, which is what makes the root cause evidence-based. Unknown values (None) never produce a finding.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "warning", "critical"]
Agent = Literal["device_diagnostic", "network", "os", "security"]
AGENT_LABEL = {"device_diagnostic": "Device Diagnostic Agent", "network": "Network Agent", "os": "OS Agent", "security": "Security Agent"}
# which read-only checks each agent needs
AGENT_CHECKS: dict[str, tuple[str, ...]] = {
    "device_diagnostic": ("health", "processes", "disk"),
    "network": ("network",),
    "os": ("processes", "services", "updates"),
    "security": ("security", "processes"),
}


class Finding(BaseModel):
    id: str
    agent: Agent
    code: str
    severity: Literal["info", "warning", "critical"]
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    suggests: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)


def _f(
    agent: Agent, code: str, severity: Severity, summary: str, evidence: dict,
    suggests: list[str] | None = None, key: str | None = None, **params: Any,
) -> Finding:
    fid = f"{agent}.{code}" + (f".{key}" if key else "")
    return Finding(
        id=fid,
        agent=agent,
        code=code,
        severity=severity,
        summary=summary,
        evidence=evidence,
        suggests=suggests or [],  # type: ignore[arg-type]
        params={k: v for k, v in params.items() if v is not None},
    )


def _apps(procs: list[dict] | None) -> list[dict]:
    return [p for p in (procs or []) if p.get("app")]


def device_agent(snap: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    h, procs, disk = snap.get("health") or {}, snap.get("processes"), snap.get("disk") or {}
    apps = _apps(procs)
    mem = h.get("memory")
    if mem is not None and mem >= 85:
        top = max(apps, key=lambda p: p.get("memory_mb") or 0, default=None)
        heavy = top if top and (top.get("memory_mb") or 0) >= 2000 else None
        out.append(
            _f(
                "device_diagnostic",
                "memory_high",
                "critical" if mem >= 92 else "warning",
                f"Memory is {mem:.0f}% used" + (f"; {heavy['app']} alone uses {heavy['memory_mb']} MB" if heavy else ""),
                {"memory_percent": mem, **({"top_process": heavy["name"], "top_process_mb": heavy["memory_mb"]} if heavy else {})},
                ["high_memory_app"] if heavy else [],
                app=heavy["app"] if heavy else None,
            )
        )
    cpu = h.get("cpu")
    if cpu is not None and cpu >= 85:
        hot = max((p for p in apps if (p.get("cpu") or 0) >= 50), key=lambda p: p.get("cpu") or 0, default=None)
        out.append(
            _f(
                "device_diagnostic",
                "cpu_high",
                "critical" if cpu >= 95 else "warning",
                f"CPU is at {cpu:.0f}%" + (f"; {hot['app']} uses {hot['cpu']:.0f}%" if hot else ""),
                {"cpu_percent": cpu, **({"top_process": hot["name"], "top_process_cpu": hot["cpu"]} if hot else {})},
                ["high_cpu_process"] if hot else [],
                app=hot["app"] if hot else None,
            )
        )
    du = disk.get("usage", h.get("disk"))
    if du is not None and du >= 85:
        out.append(
            _f(
                "device_diagnostic",
                "disk_low",
                "critical" if du >= 92 else "warning",
                f"Disk is {du:.0f}% full" + (f" with {disk['temp_files_gb']} GB of temporary files" if disk.get("temp_files_gb") else ""),
                {"disk_percent": du, "free_gb": disk.get("free_gb"), "temp_files_gb": disk.get("temp_files_gb")},
                ["disk_space_low"],
            )
        )
    bat = h.get("battery")
    if bat is not None and bat < 15:
        out.append(_f("device_diagnostic", "battery_low", "info", f"Battery at {bat:.0f}%", {"battery_percent": bat}))
    return out


def network_agent(snap: dict[str, Any]) -> list[Finding]:
    n = snap.get("network") or snap.get("dns")
    if not n:
        return []
    out: list[Finding] = []
    if n.get("interface_up") is False:
        out.append(_f("network", "no_interface", "critical", "No active network interface", {"interface_up": False}, ["weak_wifi"]))
    if n.get("gateway_reachable") is False:
        out.append(_f("network", "gateway_unreachable", "critical", "The default gateway does not answer", {"gateway_reachable": False}))
    if n.get("internet_reachable") is False:
        out.append(_f("network", "internet_unreachable", "warning", "No outbound connectivity", {"internet_reachable": False}))
    if n.get("dns_ok") is False:
        out.append(
            _f(
                "network",
                "dns_failed",
                "critical",
                "DNS lookups fail" + (f" (servers: {', '.join(n['dns_servers'])})" if n.get("dns_servers") else ""),
                {"dns_ok": False, "dns_servers": n.get("dns_servers")},
                ["dns_resolution_failure"],
            )
        )
    if n.get("vpn_connected") is False:
        err = n.get("vpn_error") or ""
        cert = "certificate" in err.lower()
        out.append(
            _f(
                "network",
                "vpn_cert_error" if cert else "vpn_down",
                "critical" if cert else "warning",
                f"VPN is not connected: {err or 'no tunnel'}",
                {"vpn_connected": False, "vpn_error": err or None, "gateway_reachable": n.get("gateway_reachable")},
                ["vpn_certificate_invalid"] if cert else ["vpn_session_dropped"],
            )
        )
    sig, lat = n.get("wifi_signal_dbm"), n.get("latency_ms")
    if (sig is not None and sig <= -75) or (lat is not None and lat >= 200):
        out.append(
            _f(
                "network",
                "weak_wifi",
                "warning",
                f"Weak Wi-Fi: signal {sig} dBm, latency {lat} ms",
                {"wifi_signal_dbm": sig, "latency_ms": lat},
                ["weak_wifi"],
            )
        )
    return out


def os_agent(snap: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    for p in _apps(snap.get("processes")):
        if p.get("status") == "crashed":
            out.append(
                _f(
                    "os",
                    "app_crashed",
                    "critical",
                    f"{p['app']} has crashed {p.get('crash_count', 1)} time(s) and is not running",
                    {"process": p["name"], "status": "crashed", "crash_count": p.get("crash_count")},
                    ["application_crash"],
                    key=p["app"],
                    app=p["app"],
                )
            )
        elif p.get("responding") is False:
            sug = (
                ["high_memory_app"]
                if (p.get("memory_mb") or 0) >= 2000
                else ["high_cpu_process"]
                if (p.get("cpu") or 0) >= 50
                else ["application_crash"]
            )
            out.append(
                _f(
                    "os",
                    "app_not_responding",
                    "warning",
                    f"{p['app']} is not responding ({p.get('memory_mb')} MB, {p.get('cpu')}% CPU)",
                    {"process": p["name"], "memory_mb": p.get("memory_mb"), "cpu_percent": p.get("cpu"), "responding": False},
                    sug,
                    key=p["app"],
                    app=p["app"],
                )
            )
    for name, st in (snap.get("services") or {}).items():
        if st == "stopped":
            out.append(
                _f(
                    "os",
                    "service_stopped",
                    "warning",
                    f"Service {name} is stopped",
                    {"service": name, "state": st},
                    ["service_stopped"],
                    key=name,
                    service=name,
                )
            )
    up = snap.get("updates")
    if up and (up.get("pending", 0) >= 5 or up.get("reboot_required")):
        out.append(
            _f(
                "os",
                "updates_pending",
                "warning",
                f"{up.get('pending')} OS updates pending" + (", reboot required" if up.get("reboot_required") else ""),
                dict(up),
                ["pending_os_updates"],
            )
        )
    return out


def security_agent(snap: dict[str, Any]) -> list[Finding]:
    sec = snap.get("security")
    if not sec:
        return []
    out: list[Finding] = []
    if sec.get("suspicious_processes"):
        out.append(
            _f(
                "security",
                "suspicious_process",
                "critical",
                f"Suspicious process: {', '.join(sec['suspicious_processes'])}",
                {"suspicious_processes": sec["suspicious_processes"]},
                ["malware_suspected"],
            )
        )
    if sec.get("av_enabled") is False or sec.get("firewall_enabled") is False:
        out.append(
            _f(
                "security",
                "protection_disabled",
                "critical",
                "Endpoint protection or firewall is turned off",
                {"av_enabled": sec.get("av_enabled"), "firewall_enabled": sec.get("firewall_enabled")},
                ["security_protection_disabled"],
            )
        )
    elif (sec.get("definitions_age_days") or 0) > 14:
        out.append(
            _f(
                "security",
                "definitions_stale",
                "warning",
                f"Malware definitions are {sec['definitions_age_days']} days old",
                {"definitions_age_days": sec["definitions_age_days"]},
                ["security_protection_disabled"],
            )
        )
    return out


AGENTS = {"device_diagnostic": device_agent, "network": network_agent, "os": os_agent, "security": security_agent}


def analyze(snap: dict[str, Any], hostname: str = "", agents: list[str] | None = None) -> list[Finding]:
    out: list[Finding] = []
    for name in agents or list(AGENTS):
        out += AGENTS[name](snap)
    return out


def agent_output(agent: str, findings: list[Finding], checks_run: list[str], failed: list[str]) -> dict[str, Any]:
    """The blueprint's per-agent output shape. `confidence` is coverage of the agent's checks, not a calibrated probability."""
    mine = [f for f in findings if f.agent == agent]
    worst = next((f for sev in ("critical", "warning", "info") for f in mine if f.severity == sev), None)
    needed = AGENT_CHECKS[agent]
    coverage = sum(1 for c in needed if c in checks_run and c not in failed) / len(needed)
    return {
        "agent": agent,
        "label": AGENT_LABEL[agent],
        "status": "failed" if coverage == 0 else "completed",
        "issue": worst.code if worst else None,
        "confidence": round(coverage * (0.95 if mine else 0.8), 2),
        "evidence": [f.id for f in mine],
        "findings": [f.model_dump() for f in mine],
        "recommended_next_step": (worst.suggests[0] if worst and worst.suggests else "no_action_needed" if not mine else "review"),
    }
