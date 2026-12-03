"""Deterministic NEXUS parts: simulator, diagnostic agents, risk policy, matching score, real read-only diagnostics, host probe."""

from __future__ import annotations

import threading
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.agents.nexus import analyzers, policy
from app.device_gateway import realdiag, simulator
from app.device_gateway.actions import CATALOG, ISSUE_CODES, ISSUE_SKILLS, action_for
from app.device_gateway.adapters import HostProbeAdapter, SimulatedDeviceAdapter
from app.device_gateway.base import DeviceError, DeviceOffline, NotSupported
from app.simulator import playbooks
from app.workforce import matching

PROBE_PATH = Path(__file__).resolve().parents[1] / "host_probe" / "nexus_probe.py"
W = {"K": 0.35, "A": 0.20, "W": 0.20, "H": 0.15, "C": 0.10}


def dev(profile: str, os_type: str = "windows", env: str = "simulated"):
    return SimpleNamespace(
        hostname="HOST", os_type=os_type, os_version="x", model="m", environment=env, status="online", state=simulator.new_state(os_type, profile)
    )


def snap(d) -> dict:
    return {k: simulator.read(d, k) for k in ("health", "processes", "network", "services", "disk", "security", "updates")}


@pytest.mark.parametrize(
    "profile, expected",
    [
        ("healthy", set()),
        ("demo_slow_vpn", {"high_memory_app", "vpn_certificate_invalid"}),
        ("disk_full", {"disk_space_low"}),
        ("dns_broken", {"dns_resolution_failure"}),
        ("vpn_dropped", {"vpn_session_dropped"}),
        ("printer_service", {"service_stopped"}),
        ("app_crash", {"application_crash"}),
        ("high_cpu", {"high_cpu_process"}),
        ("weak_wifi", {"weak_wifi"}),
        ("updates_pending", {"pending_os_updates"}),
        ("malware", {"malware_suspected"}),
        ("protection_off", {"security_protection_disabled"}),
    ],
)
def test_specialist_agents_find_each_fault(profile, expected):
    findings = analyzers.analyze(snap(dev(profile)))
    suggested = {s for f in findings if f.severity != "info" for s in f.suggests[:1]}
    assert suggested == expected
    for f in findings:  # every finding carries measured evidence and stable ids
        assert f.evidence and f.id.startswith(f.agent)


def test_unknown_values_never_produce_findings():
    real_like = {
        "health": {"cpu": None, "memory": None, "disk": None, "battery": None},
        "network": {"dns_ok": None, "vpn_connected": None},
        "security": None,
        "updates": None,
    }
    assert analyzers.analyze(real_like) == []


def test_agent_output_shape_matches_blueprint():
    f = analyzers.analyze(snap(dev("vpn_cert")))
    out = analyzers.agent_output("network", f, ["network"], [])
    assert out["agent"] == "network" and out["status"] == "completed" and out["issue"] == "vpn_cert_error"
    assert out["evidence"] == ["network.vpn_cert_error"] and out["recommended_next_step"] == "vpn_certificate_invalid" and 0 < out["confidence"] <= 1


async def test_simulated_remediation_changes_only_what_it_fixes():
    a = SimulatedDeviceAdapter()
    d = dev("demo_slow_vpn")
    out = await a.execute_remediation(d, "restart_simulated_app", {"app": "Teams"})
    d.state = out["state"]
    assert d.state["memory"] < 85 and d.state["apps"]["Teams"]["responding"]
    assert d.state["network"]["vpn_connected"] is False  # the VPN problem is untouched
    checks = await a.verify_action(d, "restart_simulated_app", {"app": "Teams"})
    assert all(c["passed"] for c in checks)
    # reconnecting the VPN does not fix an expired certificate: verification must fail
    d.state = (await a.execute_remediation(d, "reconnect_simulated_vpn", {}))["state"]
    assert not all(c["passed"] for c in await a.verify_action(d, "reconnect_simulated_vpn", {}))


def test_simulator_refuses_unknown_targets_and_offline_devices():
    d = dev("healthy")
    with pytest.raises(DeviceError):
        simulator.remediate(d, "restart_simulated_service", {"service": "sshd-not-allowlisted"})
    with pytest.raises(DeviceError):
        simulator.remediate(d, "restart_simulated_app", {"app": "Photoshop"})
    with pytest.raises(NotSupported):
        simulator.remediate(d, "format_disk", {})
    with pytest.raises(DeviceOffline):
        simulator.read(dev("offline"), "health")


def test_engineer_fix_clears_the_fault():
    d = dev("demo_slow_vpn")
    out = simulator.engineer_fix(d, "renew_vpn_certificate")
    d.state = out["state"]
    assert out["removed"] == ["vpn_certificate_expired"] and simulator.check(d, "vpn_connected", {})["passed"]


def test_catalog_covers_every_issue_and_skill():
    for code in ISSUE_CODES:
        assert action_for(code) is not None and code in ISSUE_SKILLS
    assert {a.risk for a in CATALOG.values()} == {"R1", "R2", "R3"}
    assert all(not a.executable for a in CATALOG.values() if a.risk == "R3")


@pytest.mark.parametrize(
    "action, env, issues, auto_r1, outcome",
    [
        ("clear_simulated_temp_files", "simulated", set(), True, "auto"),
        ("clear_simulated_temp_files", "simulated", set(), False, "approval"),
        ("restart_simulated_app", "simulated", set(), True, "approval"),  # R2 never automatic
        ("renew_vpn_certificate", "simulated", set(), True, "blocked"),  # R3 never
        ("restart_simulated_app", "host_probe", set(), True, "blocked"),  # real devices are read-only
        ("restart_simulated_app", "simulated", {"malware_suspected"}, True, "blocked"),  # security freeze
        ("rm_rf", "simulated", set(), True, "blocked"),  # not in the allowlist
    ],
)
def test_risk_policy(action, env, issues, auto_r1, outcome):
    assert policy.decide(action, device_environment=env, open_issue_codes=issues, org_settings={"autonomous_r1": auto_r1}).outcome == outcome


def _profile(name, skills, *, availability="available", active=0, cap=3, completed=0, declined=0):
    e = SimpleNamespace(id=name, name=name, status="active", availability=availability, max_concurrent=cap)
    sk = {k: {"proficiency": lvl, "certified_until": cert, "requires_certification": req} for k, (lvl, cert, req) in skills.items()}
    return matching.Profile(e, sk, active=active, completed=completed, declined=declined)  # type: ignore[arg-type]


def test_matching_hard_filters_then_score():
    today = date.today()
    good = _profile("daniel", {"vpn": (5, today + timedelta(days=30), True), "networking": (5, None, False)})
    lapsed = _profile("sofia", {"vpn": (5, today - timedelta(days=1), True), "networking": (5, None, False)})
    full = _profile("busy", {"vpn": (5, today + timedelta(days=30), True), "networking": (5, None, False)}, active=3)
    away = _profile("away", {"vpn": (5, today + timedelta(days=30), True), "networking": (5, None, False)}, availability="offline")
    weak = _profile("weak", {"networking": (5, None, False)})
    req = ["vpn", "networking"]
    c = {p.employee.name: matching.evaluate(p, req, W) for p in (good, lapsed, full, away, weak)}
    assert c["daniel"].eligible and not any(c[n].eligible for n in ("sofia", "busy", "away", "weak"))
    assert "certification" in c["sofia"].reasons[0] and "capacity" in c["busy"].reasons[0] and "offline" in c["away"].reasons
    # S = 0.35K + 0.20A + 0.20W + 0.15H + 0.10C with K=100, A=100, W=100, H=50 (no history), C=100
    assert c["daniel"].factors == {"K": 100.0, "A": 100.0, "W": 100.0, "H": 50.0, "C": 100.0} and c["daniel"].score == 92.5
    assert matching.evaluate(good, req, W, excluded={"daniel"}).eligible is False


def test_history_factor_is_smoothed():
    assert _profile("x", {}).history == 50.0
    assert _profile("x", {}, completed=8, declined=0).history == 90.0
    assert _profile("x", {}, completed=0, declined=3).history == 20.0


def test_playbook_steps_follow_technician_states():
    title, steps = playbooks.steps_for([{"issue_code": "vpn_certificate_invalid", "params": {}}])
    states = [s["task_state"] for s in steps]
    assert states == ["reviewing_diagnostics", "investigating", "requesting_approval", "performing_repair", "verifying", "completed"]
    assert steps[-2]["checks"] == ["vpn_connected"] and "VPN" in title


def test_real_readonly_diagnostics_in_this_container():
    for section in ("inventory", "health", "processes", "network", "disk"):
        assert realdiag.collect(section) is not None
    h = realdiag.collect("health")
    assert 0 <= h["memory"] <= 100 and h["uptime_hours"] >= 0
    assert realdiag.collect("security") is None  # not measurable without privileges: reported unknown
    assert realdiag.collect("services", ["bad name; rm -rf /"]) == {}  # names are pattern-checked


async def test_host_probe_round_trip_and_token():
    import importlib.util
    from http.server import ThreadingHTTPServer

    spec = importlib.util.spec_from_file_location("nexus_probe", PROBE_PATH)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.make_handler("s3cret"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        d = SimpleNamespace(hostname="THIS-COMPUTER")
        good = HostProbeAdapter(url, "s3cret")
        h = await good.get_health(d)
        assert 0 <= h["memory"] <= 100
        with pytest.raises(DeviceError):
            await HostProbeAdapter(url, "wrong").get_health(d)
        with pytest.raises(NotSupported):
            await good.execute_remediation(d, "restart_simulated_app", {"app": "x"})  # real devices: read-only
        async with httpx.AsyncClient(timeout=3) as c:
            assert (await c.post(f"{url}/v1/health", headers={"X-Probe-Token": "s3cret"})).status_code == 405
            assert (await c.get(f"{url}/health")).json() == {"ok": True}
        with pytest.raises(DeviceOffline):
            await HostProbeAdapter("http://127.0.0.1:1", "x", timeout_s=1).get_health(d)
    finally:
        srv.shutdown()


def test_triage_secondary_categories_are_distinct():
    from app.agents.nexus.schemas import Triage

    t = Triage(category="performance", secondary_categories=["performance", "vpn", "vpn"], severity="sev2", urgency="high",
               summary="slow", in_scope=True, confidence=0.7)
    assert t.secondary_categories == ["vpn"]
