"""Request dependencies for the API, including bearer authentication."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer

from .security import decode_access_token

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_container(request: Request):
    return request.app.state.container


def get_current_user(
    token: Annotated[str, Depends(_oauth2_scheme)],
    container=Depends(get_container),
) -> dict:
    user_id = decode_access_token(token, container.settings)
    return container.auth.get_user(user_id)
