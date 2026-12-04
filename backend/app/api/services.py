from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.schemas.base import PaginatedResponse
from app.schemas.service import ServiceCreate, ServiceResponse, ServiceUpdate
from app.services.errors import ResourceConflict
from app.services.service_catalog_service import (
    create_service,
    deactivate_service,
    get_service,
    list_services,
    update_service,
)


router = APIRouter(
    prefix="/api/v1/services",
    tags=["services"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=PaginatedResponse[ServiceResponse])
def read_services(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    is_active: bool | None = None,
    db: Session = Depends(get_db),
) -> PaginatedResponse[ServiceResponse]:
    services, total = list_services(
        db,
        page=page,
        page_size=page_size,
        search=search,
        is_active=is_active,
    )
    return PaginatedResponse[ServiceResponse](
        items=[ServiceResponse.model_validate(service) for service in services],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{service_id}", response_model=ServiceResponse)
def read_service(
    service_id: int,
    db: Session = Depends(get_db),
) -> ServiceResponse:
    service = get_service(db, service_id)
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return ServiceResponse.model_validate(service)


@router.post(
    "",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_service(
    payload: ServiceCreate,
    db: Session = Depends(get_db),
) -> ServiceResponse:
    try:
        service = create_service(db, payload)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ServiceResponse.model_validate(service)


@router.patch("/{service_id}", response_model=ServiceResponse)
def edit_service(
    service_id: int,
    payload: ServiceUpdate,
    db: Session = Depends(get_db),
) -> ServiceResponse:
    try:
        service = update_service(db, service_id, payload)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return ServiceResponse.model_validate(service)


@router.delete("/{service_id}", response_model=ServiceResponse)
def remove_service(
    service_id: int,
    db: Session = Depends(get_db),
) -> ServiceResponse:
    service = deactivate_service(db, service_id)
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return ServiceResponse.model_validate(service)
