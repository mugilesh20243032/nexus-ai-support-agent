"""Run the MCP ticket-action server: python -m app.mcp_server  (Streamable HTTP on :8200/mcp)."""
import os

import uvicorn
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..config import get_settings
from ..db.session import init_engine
from ..shared.logging import configure_logging
from .server import mcp


def build_app():
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    init_engine(s.database_url.get_secret_value(), pool_size=5)
    # host 0.0.0.0: reachable from the API container over the private Docker network (no host port is published)
    app = mcp.streamable_http_app(host="0.0.0.0", stateless_http=True, json_response=True)
    app.router.routes.append(Route("/health", lambda _: JSONResponse({"ok": True}), methods=["GET"]))
    return app


if __name__ == "__main__":
    uvicorn.run(build_app(), host="0.0.0.0", port=int(os.getenv("MCP_PORT", "8200")), log_config=None)
