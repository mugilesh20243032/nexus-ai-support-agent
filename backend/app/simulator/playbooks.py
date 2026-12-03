"""Predefined technician playbooks: what a (simulated) engineer does for each kind of issue the agent could not fix."""

from __future__ import annotations

from typing import Any

# issue code -> (playbook title, engineer fix in simulator.ENGINEER_FIXES, verification checks; {app}/{service} filled from params)
FIXES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "vpn_certificate_invalid": ("Re-issue VPN client certificate", "renew_vpn_certificate", ("vpn_connected",)),
    "vpn_session_dropped": ("Repair VPN client profile", "renew_vpn_certificate", ("vpn_connected",)),
    "dns_resolution_failure": ("Repair DNS settings", "repair_dns_settings", ("dns_ok",)),
    "weak_wifi": ("Update Wi-Fi adapter driver", "replace_wifi_adapter_driver", ("wifi_ok",)),
    "malware_suspected": ("Quarantine and full malware scan", "quarantine_and_scan", ("no_suspicious_processes",)),
    "security_protection_disabled": ("Re-enable endpoint protection", "re_enable_protection", ("protection_enabled",)),
    "pending_os_updates": ("Install OS updates and reboot", "install_os_updates", ("updates_installed",)),
    "high_memory_app": ("Repair {app} installation", "reimage_application", ("app_responding:{app}", "memory_below_85")),
    "high_cpu_process": ("Repair {app} installation", "reimage_application", ("app_responding:{app}", "cpu_below_85")),
    "application_crash": ("Repair {app} installation", "reimage_application", ("app_responding:{app}",)),
    "disk_space_low": ("Free disk space", "free_disk_space", ("disk_below_85",)),
    "service_stopped": ("Restore service {service}", "restart_service", ("service_running:{service}",)),
}
CHANGE_CONTROL = {"malware_suspected", "security_protection_disabled", "pending_os_updates", "vpn_certificate_invalid"}


def steps_for(issues: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Ordered steps: review -> investigate -> (change approval) -> one repair per issue -> verify -> close."""
    known = [i for i in issues if i.get("issue_code") in FIXES]
    title = " + ".join(FIXES[i["issue_code"]][0].format(**_p(i)) for i in known) or "General troubleshooting"
    steps: list[dict[str, Any]] = [
        {"task_name": "Review the agent's diagnostic report", "task_state": "reviewing_diagnostics", "kind": "review"},
        {"task_name": "Investigate on the device", "task_state": "investigating", "kind": "investigate"},
    ]
    if any(i["issue_code"] in CHANGE_CONTROL for i in known):
        steps.append({"task_name": "Log the change for change control", "task_state": "requesting_approval", "kind": "change_log"})
    checks: list[str] = []
    for i in known:
        name, fix, chk = FIXES[i["issue_code"]]
        steps.append(
            {"task_name": name.format(**_p(i)), "task_state": "performing_repair", "kind": "repair", "fix_id": fix, "issue_code": i["issue_code"]}
        )
        checks += [c.format(**_p(i)) for c in chk]
    steps.append({"task_name": "Verify the device is healthy", "task_state": "verifying", "kind": "verify", "checks": list(dict.fromkeys(checks))})
    steps.append({"task_name": "Close the incident and notify the employee", "task_state": "completed", "kind": "close"})
    return title[:40], steps


def _p(issue: dict[str, Any]) -> dict[str, str]:
    p = issue.get("params") or {}
    return {"app": p.get("app") or "the application", "service": p.get("service") or "the service"}
