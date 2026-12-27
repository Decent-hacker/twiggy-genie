import os
from collections import deque
from hashlib import sha256
from math import ceil
from secrets import token_urlsafe
from threading import Lock
from time import monotonic, time
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import Basket, Login, User
from app.mcp.contracts import Account, Preferences, Profile

router = APIRouter(prefix="/api")
hasher = PasswordHasher()
dummy = hasher.hash(token_urlsafe(32))
COOKIE = "twiggy_session"
TTL = 3600
DAY = 24 * 3600
WEEK = 7 * DAY  # Browser logins, renewed while they are used.
APP_TOKEN = "mcp."  # Starts the token of an app that its user allowed. For /mcp only.


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr = Field(min_length=10, max_length=128)


class SavedProfile(Profile):
    address: str = Field(min_length=1, max_length=250, pattern=r"\S")
    # A page from before this field leaves it out. That must not erase the answers.
    preferences: Preferences | None = None


class Signup(Credentials):
    profile: SavedProfile


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def unauthorized():
    return HTTPException(
        401, "Authentication required", headers={"WWW-Authenticate": "Bearer"}
    )


def credential(request: Request, browser=True) -> str:
    header = request.headers.get("authorization")
    if header is not None:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise unauthorized()
        if browser and token.startswith(APP_TOKEN):
            raise unauthorized()
    elif browser and request.headers.get("x-twiggy-client") == "web":
        token = request.cookies.get(COOKIE, "")
        if not token:
            raise unauthorized()
    else:
        raise unauthorized()
    return digest(token)


def identity(db: Session, key: str, lock=False) -> User:
    stmt = (
        select(User).join(Login).where(Login.digest == key, Login.expires_at > time())
    )
    if lock:
        stmt = stmt.with_for_update()
    user = db.scalar(stmt)
    if user is None:
        raise unauthorized()
    return user


def database(request: Request):
    with Session(request.app.state.engine) as db, db.begin():
        yield db


Database = Annotated[Session, Depends(database, scope="function")]


def set_cookie(request: Request, response: Response, token: str):
    response.set_cookie(
        COOKIE,
        token,
        max_age=WEEK,
        path="/api",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https"
        or os.getenv("TWIGGY_SECURE_COOKIE") == "1",
    )


def issue(db: Session, user: User, request: Request, response: Response, browser=True):
    db.flush()
    token = token_urlsafe(32)
    browser = browser and request.headers.get("x-twiggy-client") == "web"
    until = time() + (WEEK if browser else TTL)
    db.add(
        Login(digest=digest(token), user_id=user.id, expires_at=until, browser=browser)
    )
    db.flush()
    response.headers["Cache-Control"] = "no-store"
    if browser:
        set_cookie(request, response, token)
        return {"profile": user.account()}
    return {"token": token}


def create_user(db: Session, profile: Profile, **credentials) -> User:
    user = User(**credentials, **profile.model_dump(exclude_none=True))
    db.add(user)
    db.flush()
    db.add(Basket(user_id=user.id))
    return user


class Throttle:
    """Bound both requests and tracked addresses within a single worker."""

    def __init__(self, attempts: int, *, global_attempts: int):
        self.attempts = attempts
        self.global_attempts = global_attempts
        self.lock = Lock()
        self.hits: dict[str, deque[float]] = {}
        self.window: deque[tuple[float, str]] = deque()

    def __call__(self, request: Request):
        address = request.client.host if request.client else "unknown"
        with self.lock:
            now = monotonic()
            while self.window and self.window[0][0] <= now - 60:
                _, previous = self.window.popleft()
                self.hits[previous].popleft()
                if not self.hits[previous]:
                    del self.hits[previous]

            hits = self.hits.get(address)
            retry = 0
            if len(self.window) >= self.global_attempts:
                retry = ceil(self.window[0][0] + 60 - now)
            if hits and len(hits) >= self.attempts:
                retry = max(retry, ceil(hits[0] + 60 - now))
            if retry:
                raise HTTPException(
                    429,
                    "Too many attempts. Try again shortly.",
                    headers={"Retry-After": str(retry)},
                )
            self.hits.setdefault(address, deque()).append(now)
            self.window.append((now, address))


limit = Throttle(20, global_attempts=120)
eval_limit = Throttle(120, global_attempts=240)
demo_limit = Throttle(5, global_attempts=30)


@router.post("/auth/signup", status_code=201, dependencies=[Depends(limit)])
def signup(
    body: Signup,
    request: Request,
    response: Response,
    db: Database,
):
    hashed = hasher.hash(body.password.get_secret_value())
    try:
        user = create_user(
            db, body.profile, email=body.email.casefold(), password_hash=hashed
        )
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "Email already registered") from error
    return issue(db, user, request, response)


@router.post("/auth/login", dependencies=[Depends(limit)])
def login(
    body: Credentials,
    request: Request,
    response: Response,
    db: Database,
):
    user = db.scalar(select(User).where(User.email == body.email.casefold()))
    try:
        hasher.verify(
            user.password_hash if user and user.password_hash else dummy,
            body.password.get_secret_value(),
        )
    except VerifyMismatchError as error:
        raise HTTPException(401, "Invalid email or password") from error
    if not user:
        raise unauthorized()
    return issue(db, user, request, response)


@router.post("/auth/demo", status_code=201)
def demo(request: Request, response: Response, db: Database):
    """A fresh account in one tap. Nobody knows its password, so it cannot be shared."""
    if request.headers.get("x-twiggy-client") != "web":
        raise HTTPException(400, "Open the website to try the demo")
    demo_limit(request)
    user = create_user(
        db,
        SavedProfile(
            city="Bengaluru",
            diet="nonveg",
            allergens=[],
            budget=800,
            address="Demo address, MG Road",
        ),
        email=f"demo-{token_urlsafe(16).casefold()}@demo.invalid",
        password_hash=hasher.hash(token_urlsafe(32)),
    )
    return issue(db, user, request, response)


@router.post("/auth/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: Database,
):
    key = credential(request)
    identity(db, key, lock=True)
    db.delete(db.get_one(Login, key))
    if not request.headers.get("authorization"):
        response.delete_cookie(COOKIE, path="/api")


@router.post("/eval/token", dependencies=[Depends(eval_limit)])
def eval_token(
    profile: Profile,
    request: Request,
    response: Response,
    db: Database,
):
    return issue(db, create_user(db, profile), request, response, browser=False)


@router.get("/profile")
def get_profile(
    request: Request,
    response: Response,
    db: Database,
) -> Account:
    response.headers["Cache-Control"] = "no-store"
    key = credential(request)
    user = identity(db, key)
    login = db.get_one(Login, key)
    if (
        login.browser
        and not request.headers.get("authorization")
        and login.expires_at <= time() + WEEK - DAY
    ):
        login.expires_at = time() + WEEK
        set_cookie(request, response, request.cookies[COOKIE])
    return user.account()


@router.put("/profile")
def update_profile(
    body: SavedProfile,
    request: Request,
    db: Database,
) -> Account:
    user = identity(db, credential(request), lock=True)
    if user.email is None:
        raise HTTPException(403, "Evaluation profiles are fixed")
    basket = db.get_one(Basket, user.id)
    rules = body.model_dump(exclude={"preferences"})
    if user.profile().model_dump() != rules:
        for name, value in rules.items():
            setattr(user, name, value)
        basket.items = {}
        basket.stop_sharing()
        basket.limits = {}
        basket.preview = basket.expires_at = basket.preview_owner = None
    if body.preferences is not None and body.preferences != user.likes():
        # What the user likes never decides what is allowed, so the cart can stay.
        # A yes was for the order as it was shown, so the approval cannot.
        user.preferences = body.preferences.model_dump()
        basket.preview = basket.expires_at = basket.preview_owner = None
    return user.account()
