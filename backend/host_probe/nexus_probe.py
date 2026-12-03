"""NEXUS host probe: real, READ-ONLY diagnostics of this computer for the NEXUS device gateway.

Run it on the machine you want NEXUS to diagnose (Windows or Linux, Python 3.10+, `pip install psutil`):

    python backend/host_probe/nexus_probe.py --token <secret>          # or set NEXUS_PROBE_TOKEN

then start the API with HOST_PROBE_URL=http://host.docker.internal:8765 and HOST_PROBE_TOKEN=<secret>.

Safety:
- GET only, a fixed list of sections, no shell commands, no file access, nothing is ever changed on this computer.
- Every request needs the token (compared in constant time). Listens on 127.0.0.1 unless you pass --host.
- Process names, disk/CPU/memory figures and network reachability leave this machine; command lines, file names and
  user data do not.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "device_gateway"))
import realdiag  # noqa: E402  (one implementation shared with the API's container adapter)

SECTIONS = {"inventory", "health", "processes", "network", "dns", "services", "disk", "security", "updates"}


def make_handler(token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "nexus-probe/1"

        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, {"ok": True})
            if not hmac.compare_digest(self.headers.get("X-Probe-Token", ""), token):
                return self._send(401, {"error": "bad token"})
            parts = url.path.strip("/").split("/")
            if len(parts) != 2 or parts[0] != "v1" or parts[1] not in SECTIONS:
                return self._send(404, {"error": "unknown section"})
            names = [n for n in parse_qs(url.query).get("names", [""])[0].split(",") if n]
            try:
                data = realdiag.collect(parts[1], names)
            except Exception as e:  # report, never crash the probe
                return self._send(500, {"error": type(e).__name__})
            return self._send(200, {"section": parts[1], "source": "real", "data": data})

        def do_POST(self) -> None:  # noqa: N802
            self._send(405, {"error": "read-only probe"})

        do_PUT = do_DELETE = do_PATCH = do_POST

        def log_message(self, fmt: str, *args) -> None:
            sys.stderr.write("probe: " + fmt % args + "\n")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default=os.getenv("NEXUS_PROBE_TOKEN"))
    a = ap.parse_args()
    token = a.token or secrets.token_urlsafe(24)
    if not a.token:
        print(f"No token given; generated one for this session: {token}")
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(token))
    print(f"NEXUS host probe (read-only) on http://{a.host}:{a.port}  sections: {', '.join(sorted(SECTIONS))}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
