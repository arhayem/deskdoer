"""Run the MCP server over local HTTP inside the menu bar app (127.0.0.1 only, bearer token)."""

from __future__ import annotations

import errno
import hmac
import secrets
import socket
import threading

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

from .common import load_config
from .safelog import log
from .server import build
from .services import save_config

HOST, DEFAULT_PORT = "127.0.0.1", 3418


def settings() -> tuple[int, str]:
    """Port and access token, creating the token on first run."""
    cfg = load_config()
    if not cfg.get("http_token"):
        cfg["http_token"] = secrets.token_urlsafe(32)
        save_config(cfg)
    return int(cfg.get("http_port", DEFAULT_PORT)), cfg["http_token"]


class _TokenGate:
    """Reject any request without 'Authorization: Bearer <token>'."""

    def __init__(self, app, token: str):
        self.app = app
        self.set_token(token)

    def set_token(self, token: str) -> None:
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(got, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"Deskdoer: missing or wrong access token"})
                return
        await self.app(scope, receive, send)


class HttpServer:
    def __init__(self, port: int | None = None) -> None:
        self.port, self.token = settings()
        self.port = port or self.port
        self.mcp = build()
        self.error: str | None = None
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"127.0.0.1:{self.port}", f"localhost:{self.port}"],
            allowed_origins=[],
        )
        app = self.mcp.streamable_http_app(host=HOST, transport_security=security)
        self.gate = _TokenGate(app, self.token)
        config = uvicorn.Config(self.gate, host=HOST, port=self.port,
                                log_level="warning", log_config=None, lifespan="on")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._run, name="deskdoer-http", daemon=True)

    def _run(self) -> None:
        try:
            self.server.run()
        except BaseException:
            self.error = "stopped"
            log.exception("the server stopped")

    def port_taken(self) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((HOST, self.port))
            except OSError as e:
                return e.errno in (errno.EADDRINUSE, errno.EACCES)
        return False

    def start(self) -> None:
        if self.port_taken():
            self.error = "port"
            log.warning("the port is in use by another program")
            return
        self.thread.start()

    @property
    def running(self) -> bool:
        return self.thread.is_alive() and self.server.started

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/mcp"

    def rotate_token(self) -> str:
        """Make a new access token; requests with the old one are refused from now on."""
        cfg = load_config()
        cfg["http_token"] = secrets.token_urlsafe(32)
        save_config(cfg)
        self.token = cfg["http_token"]
        self.gate.set_token(self.token)
        return self.token

