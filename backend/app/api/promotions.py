from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.models import Admin, Promotion
from app.schemas.base import PaginatedResponse
from app.schemas.promo_redemption import PromoRedemptionWithOrderResponse
from app.schemas.promotion import (
    PromotionCreate,
    PromotionResponse,
    PromotionServiceSummary,
    PromotionUpdate,
    PromotionValidationRequest,
    PromotionValidationResponse,
    PromotionWithServicesResponse,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.promotion_service import (
    create_promotion,
    delete_promotion,
    get_promotion,
    list_promotion_redemptions,
    list_promotions,
    update_promotion,
    validate_promotion,
)


router = APIRouter(
    prefix="/api/v1/promotions",
    tags=["promotions"],
    dependencies=[Depends(get_current_admin)],
)


def _promotion_response(promotion: Promotion) -> PromotionWithServicesResponse:
    promotion_fields = PromotionResponse.model_validate(promotion).model_dump()
    return PromotionWithServicesResponse(
        **promotion_fields,
        services=[
            PromotionServiceSummary.model_validate(link.service)
            for link in promotion.promotion_services
        ],
    )


@router.get("", response_model=PaginatedResponse[PromotionWithServicesResponse])
def read_promotions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    is_active: bool | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    db: Session = Depends(get_db),
) -> PaginatedResponse[PromotionWithServicesResponse]:
    try:
        promotions, total = list_promotions(
            db,
            page=page,
            page_size=page_size,
            search=search,
            is_active=is_active,
            date_from=date_from,
            date_to=date_to,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return PaginatedResponse[PromotionWithServicesResponse](
        items=[_promotion_response(promotion) for promotion in promotions],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/validate",
    response_model=PromotionValidationResponse,
)
def validate_promotion_for_order(
    payload: PromotionValidationRequest,
    db: Session = Depends(get_db),
) -> PromotionValidationResponse:
    try:
        return validate_promotion(db, payload)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/{promotion_id}/redemptions",
    response_model=PaginatedResponse[PromoRedemptionWithOrderResponse],
)
def read_promotion_redemptions(
    promotion_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[PromoRedemptionWithOrderResponse]:
    history = list_promotion_redemptions(
        db,
        promotion_id,
        page=page,
        page_size=page_size,
    )
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion not found",
        )
    redemptions, total = history
    return PaginatedResponse[PromoRedemptionWithOrderResponse](
        items=[
            PromoRedemptionWithOrderResponse.model_validate(redemption)
            for redemption in redemptions
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{promotion_id}",
    response_model=PromotionWithServicesResponse,
)
def read_promotion(
    promotion_id: int,
    db: Session = Depends(get_db),
) -> PromotionWithServicesResponse:
    promotion = get_promotion(db, promotion_id)
    if promotion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion not found",
        )
    return _promotion_response(promotion)


@router.post(
    "",
    response_model=PromotionWithServicesResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_promotion(
    payload: PromotionCreate,
    db: Session = Depends(get_db),
    admin: Admin = Depends(get_current_admin),
) -> PromotionWithServicesResponse:
    try:
        promotion = create_promotion(db, payload, admin_id=admin.id)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return _promotion_response(promotion)


@router.patch(
    "/{promotion_id}",
    response_model=PromotionWithServicesResponse,
)
def edit_promotion(
    promotion_id: int,
    payload: PromotionUpdate,
    db: Session = Depends(get_db),
) -> PromotionWithServicesResponse:
    try:
        promotion = update_promotion(db, promotion_id, payload)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    if promotion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion not found",
        )
    return _promotion_response(promotion)


@router.delete(
    "/{promotion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_promotion(
    promotion_id: int,
    db: Session = Depends(get_db),
) -> Response:
    try:
        deleted = delete_promotion(db, promotion_id)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
