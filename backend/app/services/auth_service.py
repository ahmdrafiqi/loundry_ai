from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Admin
from app.utils.security import create_access_token, verify_password


def authenticate_admin(
    db: Session,
    email: str,
    password: str,
) -> Admin | None:
    admin = db.scalar(select(Admin).where(Admin.email == email))
    if admin is None:
        return None

    password_is_valid = verify_password(password, admin.password)
    if not password_is_valid or not admin.is_active:
        return None

    return admin


def create_admin_access_token(admin: Admin) -> str:
    return create_access_token(admin.id)
