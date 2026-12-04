import getpass
import sys
from collections.abc import Callable

from pydantic import EmailStr, TypeAdapter, ValidationError
from pwdlib.exceptions import HashGenerationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models import Admin
from app.schemas.admin import AdminCreate
from app.utils.security import hash_password


MIN_PASSWORD_LENGTH = 12


class BootstrapError(Exception):
    pass


class BootstrapInputError(Exception):
    pass


def collect_admin_details(
    input_fn: Callable[[str], str] = input,
    password_fn: Callable[[str], str] = getpass.getpass,
) -> AdminCreate:
    name = input_fn("Admin name: ").strip()
    if not name or len(name) > 100:
        raise BootstrapInputError("Name must contain 1 to 100 characters.")

    raw_email = input_fn("Admin email: ").strip()
    try:
        email = TypeAdapter(EmailStr).validate_python(raw_email)
    except ValidationError:
        raise BootstrapInputError("Enter a valid Admin email address.") from None

    password = password_fn("Password (hidden): ")
    confirmation = password_fn("Confirm password (hidden): ")
    if password != confirmation:
        raise BootstrapInputError("Passwords do not match.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise BootstrapInputError(
            f"Password must contain at least {MIN_PASSWORD_LENGTH} characters."
        )
    if len(password) > 255:
        raise BootstrapInputError("Password must not exceed 255 characters.")

    try:
        return AdminCreate(
            name=name,
            email=str(email),
            password=password,
            is_active=True,
        )
    except ValidationError:
        raise BootstrapInputError("Admin details are invalid.") from None


def create_first_admin(db: Session, details: AdminCreate) -> Admin:
    try:
        with db.begin():
            email = str(details.email)
            existing_email = db.scalar(
                select(Admin.id).where(Admin.email == email).limit(1),
            )
            if existing_email is not None:
                raise BootstrapError("That email address is already in use.")

            existing_admin = db.scalar(select(Admin.id).limit(1))
            if existing_admin is not None:
                raise BootstrapError(
                    "An Admin already exists; first-admin bootstrap is disabled."
                )

            admin = Admin(
                name=details.name,
                email=email,
                password=hash_password(details.password.get_secret_value()),
                is_active=True,
            )
            db.add(admin)
            db.flush()
    except IntegrityError:
        raise BootstrapError(
            "Admin creation conflicted with an existing database record."
        ) from None

    return admin


def run_bootstrap(
    session_factory: Callable[[], Session] = SessionLocal,
    input_fn: Callable[[str], str] = input,
    password_fn: Callable[[str], str] = getpass.getpass,
    is_interactive: bool | None = None,
    stdout: object = sys.stdout,
    stderr: object = sys.stderr,
) -> int:
    if is_interactive is None:
        is_interactive = sys.stdin.isatty()
    if not is_interactive:
        print("Run this command from an interactive terminal.", file=stderr)
        return 2

    try:
        details = collect_admin_details(input_fn, password_fn)
    except BootstrapInputError as exc:
        print(f"Input error: {exc}", file=stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        print("Admin bootstrap cancelled.", file=stderr)
        return 2

    db = session_factory()
    try:
        create_first_admin(db, details)
    except BootstrapError as exc:
        print(f"Bootstrap refused: {exc}", file=stderr)
        return 1
    except HashGenerationError:
        print("Password hashing failed; no Admin was created.", file=stderr)
        return 1
    except SQLAlchemyError:
        print("Database operation failed; no Admin was created.", file=stderr)
        return 1
    finally:
        db.close()

    print("Initial Admin created successfully.", file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_bootstrap())
