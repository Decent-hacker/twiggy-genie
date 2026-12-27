"""Pure ASGI middleware adding browser security and cache headers.

It only touches the ``http.response.start`` message, so streaming bodies (SSE,
MCP streamable HTTP) pass through chunk by chunk without buffering.
"""

from collections.abc import Iterable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The built Vite SPA is one module script and one stylesheet from /assets, a
# same-origin fetch()/SSE API, and an SVG icon. No inline code, fonts or CDNs.
# 'wasm-unsafe-eval' lets hands-free mode run its speech detector, also from
# /assets. It allows WebAssembly only, not eval().
CSP = (
    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

HSTS = "max-age=31536000"  # deliberately no includeSubDomains / preload

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "permissions-policy": "camera=(), microphone=(self), geolocation=(), payment=()",
    "cross-origin-opener-policy": "same-origin",
}

# An app may open its sign-in in a new window and wait there for the answer. The
# strict policy above would cut that window off from the app.
SIGN_IN_PATHS = ("/authorize", "/connect")

# Swagger UI / ReDoc load CDN scripts and run inline code, so the strict app
# CSP would break them. They get every other header, just no CSP.
DOCS_PATHS = ("/docs", "/docs/oauth2-redirect", "/redoc")
STATIC_PATHS = ("/", "/tiffin.svg")
STATIC_PREFIX = "/assets/"
SENSITIVE_PREFIXES = ("/api", "/mcp")


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


class ResponseHeaders:
    def __init__(
        self,
        app: ASGIApp,
        *,
        csp: str = CSP,
        docs_paths: Iterable[str] = DOCS_PATHS,
    ):
        self.app = app
        self.csp = csp
        self.docs_paths = tuple(docs_paths)

    def is_docs(self, path: str) -> bool:
        return path.rstrip("/") in self.docs_paths

    @staticmethod
    def is_static(path: str) -> bool:
        return path in STATIC_PATHS or path.startswith(STATIC_PREFIX)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        https = scope.get("scheme") == "https"

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = self.apply(
                    path, https, message["status"], message.get("headers", ())
                )
            await send(message)

        await self.app(scope, receive, wrapped)

    def apply(
        self, path: str, https: bool, status: int, raw: Iterable[tuple[bytes, bytes]]
    ) -> list[tuple[bytes, bytes]]:
        headers = list(raw)
        present = {name.lower() for name, _ in headers}

        def add(name: str, value: str) -> None:
            if name.encode() not in present:
                headers.append((name.encode(), value.encode()))

        def force(name: str, value: str) -> None:
            nonlocal headers
            headers = [h for h in headers if h[0].lower() != name.encode()]
            headers.append((name.encode(), value.encode()))
            present.add(name.encode())

        if path in SIGN_IN_PATHS:
            add("cross-origin-opener-policy", "unsafe-none")
            present.add(b"cross-origin-opener-policy")
        for name, value in SECURITY_HEADERS.items():
            add(name, value)
        if not self.is_docs(path):
            add("content-security-policy", self.csp)
        if https:
            add("strict-transport-security", HSTS)

        sensitive = any(_under(path, p) for p in SENSITIVE_PREFIXES)
        if sensitive:
            # Authenticated API, MCP and token responses: never cacheable,
            # whatever the handler said.
            force("cache-control", "no-store")
            add("pragma", "no-cache")
        elif self.is_docs(path) or (self.is_static(path) and status < 400):
            pass  # docs and the SPA/assets keep their own caching
        else:
            # Errors, unknown paths, and static misses: don't let them stick.
            force("cache-control", "no-store")
        return headers
