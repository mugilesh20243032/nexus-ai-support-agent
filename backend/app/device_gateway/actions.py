"""The only device actions that exist, with their risk class. Anything not in this catalog cannot be proposed or executed.

R0 read-only · R1 low impact (policy may authorize) · R2 moderate (explicit human approval) · R3 critical (never automated:
blocked here and routed to an authorized specialist).
"""

from __future__ import annotations

from dataclasses import dataclass, field

ISSUE_CODES = (
    "high_memory_app",
    "high_cpu_process",
    "application_crash",
    "disk_space_low",
    "dns_resolution_failure",
    "vpn_session_dropped",
    "vpn_certificate_invalid",
    "service_stopped",
    "weak_wifi",
    "pending_os_updates",
    "malware_suspected",
    "security_protection_disabled",
)


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    risk: str  # R1|R2|R3
    fixes: tuple[str, ...]  # issue codes
    params: tuple[str, ...] = ()
    impact: str = ""
    prerequisites: tuple[str, ...] = ()
    rollback: tuple[str, ...] = ()
    expected: tuple[str, ...] = ()  # verification checks (see simulator.CHECKS)
    executable: bool = True  # False: exists only so the policy can name and block it
    skills: tuple[str, ...] = field(default=())


CATALOG: dict[str, Action] = {
    a.id: a
    for a in [
        Action(
            "clear_simulated_temp_files",
            "Clear temporary files",
            "R1",
            ("disk_space_low",),
            impact="Deletes files in the temp folders only; no user documents.",
            prerequisites=("Disk usage above 85%",),
            rollback=("Temp files are disposable; nothing to restore",),
            expected=("disk_below_85",),
        ),
        Action(
            "reconnect_simulated_vpn",
            "Reconnect the VPN client",
            "R1",
            ("vpn_session_dropped",),
            impact="Drops and re-establishes the VPN tunnel (a few seconds offline).",
            prerequisites=("Gateway reachable",),
            rollback=("Reconnect again or restart the VPN client",),
            expected=("vpn_connected",),
        ),
        Action(
            "restart_simulated_app",
            "Restart an application",
            "R2",
            ("high_memory_app", "application_crash", "high_cpu_process"),
            params=("app",),
            impact="Closes and reopens the application; unsaved work in that app may be lost.",
            prerequisites=("Ask the employee to save open work",),
            rollback=("Reopen the application manually",),
            expected=("app_responding", "memory_below_85"),
        ),
        Action(
            "restart_simulated_service",
            "Restart a system service",
            "R2",
            ("service_stopped",),
            params=("service",),
            impact="Restarts one OS service; dependent features pause briefly.",
            prerequisites=("Service is allowlisted",),
            rollback=("Stop the service again if it misbehaves",),
            expected=("service_running",),
        ),
        Action(
            "repair_simulated_dns",
            "Reset DNS configuration",
            "R2",
            ("dns_resolution_failure",),
            impact="Flushes the DNS cache and restores the organization's DNS servers.",
            prerequisites=("Gateway reachable",),
            rollback=("Re-apply the previous DNS server list (recorded before the change)",),
            expected=("dns_ok",),
        ),
        # R3: named so the policy can recognise and block them. Never executable by the agent.
        Action(
            "renew_vpn_certificate",
            "Re-issue the VPN client certificate",
            "R3",
            ("vpn_certificate_invalid",),
            executable=False,
            impact="Identity change: needs a network engineer.",
            skills=("vpn", "networking"),
        ),
        Action(
            "quarantine_and_scan",
            "Quarantine the device and run a full scan",
            "R3",
            ("malware_suspected",),
            executable=False,
            impact="Security response: needs the security team.",
            skills=("endpoint_security", "incident_response"),
        ),
        Action(
            "re_enable_protection",
            "Re-enable endpoint protection",
            "R3",
            ("security_protection_disabled",),
            executable=False,
            impact="Security configuration change.",
            skills=("endpoint_security",),
        ),
        Action(
            "update_wifi_driver",
            "Update or replace the Wi-Fi adapter driver",
            "R3",
            ("weak_wifi",),
            executable=False,
            impact="Driver change: needs a network engineer.",
            skills=("wifi", "networking"),
        ),
        Action(
            "install_os_updates",
            "Install OS updates and reboot",
            "R3",
            ("pending_os_updates",),
            executable=False,
            impact="System-wide change with a reboot.",
            skills=("patch_management",),
        ),
    ]
}

# what an engineer needs for issues the agent may not fix (or failed to fix)
ISSUE_SKILLS: dict[str, tuple[str, ...]] = {
    "vpn_certificate_invalid": ("vpn", "networking"),
    "vpn_session_dropped": ("vpn", "networking"),
    "dns_resolution_failure": ("dns", "networking"),
    "weak_wifi": ("wifi", "networking"),
    "malware_suspected": ("endpoint_security", "incident_response"),
    "security_protection_disabled": ("endpoint_security",),
    "pending_os_updates": ("patch_management",),
    "disk_space_low": ("desktop_support",),
    "high_memory_app": ("desktop_support", "application_support"),
    "high_cpu_process": ("desktop_support",),
    "application_crash": ("application_support",),
    "service_stopped": ("desktop_support",),
}
SECURITY_ISSUES = {"malware_suspected", "security_protection_disabled"}


def action_for(issue_code: str) -> Action | None:
    """The catalog action for an issue: executable ones first, else the R3 entry that names who must do it."""
    options = [a for a in CATALOG.values() if issue_code in a.fixes]
    options.sort(key=lambda a: not a.executable)
    return options[0] if options else None
