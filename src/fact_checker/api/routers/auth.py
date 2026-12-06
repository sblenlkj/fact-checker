"""Register, login and current-user endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from fact_checker.api.dependencies import get_container, get_current_user
from fact_checker.api.schemas.auth import RegisterRequest, TokenResponse, UserResponse
from fact_checker.api.security import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserResponse, status_code=201)
def register(data: RegisterRequest, container=Depends(get_container)):
    return container.auth.register(data.username, data.password)


@router.post("/login", response_model=TokenResponse)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    container=Depends(get_container),
):
    user = container.auth.authenticate(form.username, form.password)
    return TokenResponse(access_token=create_access_token(user["id"], container.settings))


@router.get("/me", response_model=UserResponse)
def me(current_user: dict = Depends(get_current_user)):
    return current_user
