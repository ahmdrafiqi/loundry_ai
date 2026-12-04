from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import Admin
from app.utils.security import decode_access_token


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Admin:
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise unauthorized from None

    subject = payload.get("sub")
    if (
        payload.get("token_type") != "access"
        or not isinstance(subject, str)
        or not subject.isdecimal()
        or int(subject) < 1
    ):
        raise unauthorized

    admin = db.get(Admin, int(subject))
    if admin is None or not admin.is_active:
        raise unauthorized

    return admin
