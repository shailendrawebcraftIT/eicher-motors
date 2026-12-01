from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from app.deps import get_auth_service, get_current_user
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse, UserResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix='/auth', tags=['auth'])


@router.post('/signup', response_model=UserResponse)
async def signup(payload: SignupRequest, auth_service: AuthService = Depends(get_auth_service)):
    return await auth_service.signup(
        email=payload.email,
        password=payload.password,
        role=payload.role,
        admin_signup_key=payload.admin_signup_key,
    )


@router.post('/login', response_model=TokenResponse)
async def login(payload: LoginRequest, auth_service: AuthService = Depends(get_auth_service)):
    # JSON login for frontend
    return await auth_service.login(email=payload.email, password=payload.password)


@router.post('/token', response_model=TokenResponse)
async def token(
    form: OAuth2PasswordRequestForm = Depends(),
    auth_service: AuthService = Depends(get_auth_service),
):
    # OAuth2 form login for Swagger UI
    return await auth_service.login(email=form.username, password=form.password)


@router.get('/me', response_model=UserResponse)
async def me(current_user=Depends(get_current_user)):
    return current_user
