from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Service
from app.schemas.service import ServiceCreate, ServiceUpdate
from app.services.errors import ResourceConflict


def list_services(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    is_active: bool | None,
) -> tuple[list[Service], int]:
    filters = []
    if search:
        filters.append(Service.service_name.ilike(f"%{search.strip()}%"))
    if is_active is not None:
        filters.append(Service.is_active.is_(is_active))

    count_statement = select(func.count(Service.id))
    statement = select(Service)
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    services = db.scalars(
        statement.order_by(Service.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return services, total


def get_service(db: Session, service_id: int) -> Service | None:
    return db.get(Service, service_id)


def find_service_by_name(db: Session, service_name: str) -> Service | None:
    return db.scalar(
        select(Service).where(
            func.lower(Service.service_name) == service_name.strip().lower()
        )
    )


def create_service(db: Session, payload: ServiceCreate) -> Service:
    service = Service(**payload.model_dump())
    db.add(service)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict("A service with this name already exists") from exc
    db.refresh(service)
    return service


def update_service(
    db: Session,
    service_id: int,
    payload: ServiceUpdate,
) -> Service | None:
    service = db.get(Service, service_id)
    if service is None:
        return None

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(service, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict("A service with this name already exists") from exc
    db.refresh(service)
    return service


def deactivate_service(db: Session, service_id: int) -> Service | None:
    service = db.get(Service, service_id)
    if service is None:
        return None

    service.is_active = False
    db.commit()
    db.refresh(service)
    return service
