from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.auth import Database, credential
from app.services.commerce import Commerce


def commerce(
    request: Request,
    response: Response,
    db: Database,
    _bearer: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> Commerce:
    # Advertise bearer authentication in OpenAPI. The shared credential parser
    # also handles browser cookies and rejects malformed Authorization headers.
    response.headers["Cache-Control"] = "no-store"
    return Commerce(db, credential(request))


Shop = Annotated[Commerce, Depends(commerce)]
