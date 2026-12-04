from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.models import Admin
from app.schemas import AdminLoginRequest, AdminResponse, TokenResponse
from app.services.auth_service import authenticate_admin, create_admin_access_token


router = APIRouter(prefix="/api/v1/auth", tags=["admin authentication"])


@router.post("/login", response_model=TokenResponse)
def login(
    credentials: AdminLoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    admin = authenticate_admin(
        db,
        email=str(credentials.email),
        password=credentials.password.get_secret_value(),
    )
    if admin is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return TokenResponse(
        access_token=create_admin_access_token(admin),
        admin=AdminResponse.model_validate(admin),
    )


@router.get("/me", response_model=AdminResponse)
def get_me(
    current_admin: Admin = Depends(get_current_admin),
) -> AdminResponse:
    return AdminResponse.model_validate(current_admin)
