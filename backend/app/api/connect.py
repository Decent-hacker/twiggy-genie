"""Lets ChatGPT, Claude and other apps use /mcp with the user's own account (OAuth 2.1).

The MCP library checks the protocol: the redirect address, PKCE and the code. This file
decides which apps may ask, keeps the question until the user answers it, and turns a
yes into a login that opens /mcp and nothing else.
"""

import json
import os
import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from secrets import token_urlsafe
from threading import Lock
from time import time
from typing import NamedTuple
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.routes import cors_middleware, create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl, AnyUrl, BaseModel, ConfigDict, StrictBool
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.auth import (
    APP_TOKEN,
    WEEK,
    Database,
    Throttle,
    credential,
    digest,
    identity,
    unauthorized,
)
from app.database.models import Login
from app.mcp.auth import RESOURCE, origin

router = APIRouter(prefix="/api")
limit = Throttle(60, global_attempts=240)

# A code opens the user's account, so it only goes to these addresses. The page shows
# the name from here, because an app can register under any name it likes.
APPS = {
    "chatgpt.com": "ChatGPT",
    "claude.ai": "Claude",
    "claude.com": "Claude",
    "oauth-redirect.googleusercontent.com": "Gemini",
}
LOCAL = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?")
ASK_FOR = 600  # Seconds to sign in and answer.
CODE_FOR = 60
MAX_WAITING = 1000


def app_at(uri: str) -> tuple[str, str] | None:
    """The name and the host of the app at this address, if a code may go there."""
    url = urlsplit(uri)
    if "#" in uri:
        return None
    if url.scheme == "https" and url.netloc in APPS:
        return APPS[url.netloc], url.netloc
    if url.scheme == "http" and (local := LOCAL.fullmatch(url.netloc)):
        return "an app on this computer", local[1]
    return None


class App(OAuthClientInformationFull):
    def validate_scope(self, requested_scope: str | None) -> list[str]:
        return []  # There is one kind of access, so a scope changes nothing.


def client_id(uris: list[str]) -> str:
    """An app's id is its own addresses, so nothing is stored and a restart loses none."""
    data = json.dumps(uris, separators=(",", ":")).encode()
    return "app." + urlsafe_b64encode(data).decode().rstrip("=")


def registered(app_id: str) -> App | None:
    """Reads an id back. Anyone can write one, so the addresses are checked again."""
    data = app_id.removeprefix("app.")
    try:
        uris = json.loads(urlsafe_b64decode(data + "=" * (-len(data) % 4)))
        app = App(
            client_id=app_id,
            redirect_uris=[AnyUrl(uri) for uri in uris],
            token_endpoint_auth_method="none",
        )
    except (ValueError, TypeError, RecursionError):
        return None
    clean = [str(uri) for uri in app.redirect_uris or []]
    return app if app_id == client_id(clean) and all(map(app_at, clean)) else None


def for_us(resource: str) -> bool:
    place = resource.rstrip("/").removesuffix("/mcp")
    if public := os.getenv("TWIGGY_PUBLIC_ORIGIN"):
        return place == public.rstrip("/")
    return LOCAL.fullmatch(urlsplit(place).netloc) is not None


class Question(NamedTuple):
    app: str
    params: AuthorizationParams
    expires_at: float


class Apps(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    """Open questions and unused codes. They live for minutes, so memory is enough."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self.lock = Lock()
        self.questions: dict[str, Question] = {}
        self.codes: dict[str, AuthorizationCode] = {}

    async def get_client(self, client_id: str) -> App | None:
        return registered(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if len(uris) > 5 or not all(map(app_at, uris)):
            raise RegistrationError(
                "invalid_redirect_uri", "Twiggy cannot connect an app at this address"
            )
        client_info.client_id = client_id(uris)
        # PKCE proves that the same app comes back, so there is no secret to keep.
        client_info.token_endpoint_auth_method = "none"
        client_info.client_secret = client_info.client_secret_expires_at = None

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if params.resource and not for_us(params.resource):
            raise AuthorizeError("invalid_request", "This server has no such resource")
        key = token_urlsafe(32)
        with self.lock:
            now = time()
            for old in [k for k, q in self.questions.items() if q.expires_at <= now]:
                del self.questions[old]
            if len(self.questions) >= MAX_WAITING:
                raise AuthorizeError("temporarily_unavailable", "Try again shortly")
            self.questions[key] = Question(
                client.client_id or "", params, now + ASK_FOR
            )
        return "/connect#" + key

    def question(self, key: str, *, take=False) -> Question:
        with self.lock:
            found = self.questions.get(key)
            if found is None or found.expires_at <= time():
                raise HTTPException(404, "This request has expired")
            if take:
                del self.questions[key]
            return found

    def allow(self, question: Question, user_id: UUID) -> str:
        now, params = time(), question.params
        code = AuthorizationCode(
            code=token_urlsafe(32),
            scopes=[],
            expires_at=now + CODE_FOR,
            client_id=question.app,
            subject=str(user_id),
            **params.model_dump(exclude={"state", "scopes"}),
        )
        with self.lock:
            for old in [k for k, c in self.codes.items() if c.expires_at <= now]:
                del self.codes[old]
            self.codes[code.code] = code
        return code.code

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        with self.lock:
            code = self.codes.get(authorization_code)
        return code if code and code.expires_at > time() else None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        with self.lock:  # Of two requests with one code, only one gets a login.
            code = self.codes.pop(authorization_code.code, None)
        if code is None:
            raise TokenError("invalid_grant", "This code was already used")
        token = await run_in_threadpool(self.login, UUID(code.subject))
        return OAuthToken(access_token=token, expires_in=WEEK)

    # There are no refresh tokens. After a week the app asks the user again.
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        return None

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        raise TokenError("invalid_grant", "Ask the user to sign in again")

    # /mcp checks a token itself, and the user ends it with disconnect().
    async def load_access_token(self, token: str) -> AccessToken | None:
        return None

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        return None

    def login(self, user_id: UUID) -> str:
        token = APP_TOKEN + token_urlsafe(32)
        with Session(self.engine) as db, db.begin():
            db.add(
                Login(digest=digest(token), user_id=user_id, expires_at=time() + WEEK)
            )
        return token


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow: StrictBool


def signed_in(request: Request) -> str:
    """Only a person on the website can say yes. A token cannot make more tokens."""
    if request.headers.get("authorization") is not None:
        raise unauthorized()
    return credential(request)


@router.get("/connect/{key}")
def show_question(key: str, request: Request) -> dict[str, str]:
    params = request.app.state.apps.question(key).params
    name, host = app_at(str(params.redirect_uri)) or ("", "")
    return {"app": name, "host": host}


@router.post("/connect/{key}")
def answer_question(
    key: str, body: Answer, request: Request, db: Database
) -> dict[str, str]:
    user = identity(db, signed_in(request))
    apps: Apps = request.app.state.apps
    question = apps.question(key, take=True)
    result = (
        {"code": apps.allow(question, user.id)}
        if body.allow
        else {"error": "access_denied"}
    )
    params = question.params
    return {
        "redirect": construct_redirect_uri(
            str(params.redirect_uri), **result, state=params.state
        )
    }


@router.delete("/connect", status_code=204)
def disconnect(request: Request, db: Database):
    """Ends every login of this user that is not a browser's."""
    user = identity(db, signed_in(request))
    db.execute(delete(Login).where(Login.user_id == user.id, Login.browser.is_(False)))


async def about_the_tools(request: Request) -> JSONResponse:
    here = origin(request)
    return JSONResponse(
        {
            "resource": here + "/mcp",
            "resource_name": "Twiggy Genie",
            "authorization_servers": [here],
            "bearer_methods_supported": ["header"],
        }
    )


async def about_signing_in(request: Request) -> JSONResponse:
    here = origin(request)
    return JSONResponse(
        {
            "issuer": here,
            "authorization_endpoint": here + "/authorize",
            "token_endpoint": here + "/token",
            "registration_endpoint": here + "/register",
            "response_types_supported": ["code"],
            # The library only registers an app that names both.
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
        }
    )


def limited(app: ASGIApp) -> ASGIApp:
    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        limit(Request(scope))
        await app(scope, receive, send)

    return wrapped


def oauth_routes(apps: Apps) -> list[Route]:
    methods = ["GET", "OPTIONS"]
    pages = [
        Route(path, cors_middleware(page, methods), methods=methods)
        for path, page in (
            (RESOURCE, about_the_tools),
            (RESOURCE + "/mcp", about_the_tools),
            ("/.well-known/oauth-authorization-server", about_signing_in),
        )
    ]
    made = create_auth_routes(
        apps,
        AnyHttpUrl("http://localhost"),  # Only for the library's own page, left out.
        client_registration_options=ClientRegistrationOptions(enabled=True),
    )
    steps = [r for r in made if r.path in ("/authorize", "/token", "/register")]
    for step in steps:
        step.app = limited(step.app)
    return pages + steps
