from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import (
    Order,
    Payment,
    PromoRedemption,
    Promotion,
    PromotionService,
    Service,
)
from app.schemas.promotion import (
    DiscountType,
    PromotionCreate,
    PromotionUpdate,
    PromotionValidationRequest,
    PromotionValidationResponse,
    PromotionDiscountPreview,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)


_CENT = Decimal("0.01")


def _promotion_query():
    return select(Promotion).options(
        selectinload(Promotion.promotion_services).joinedload(
            PromotionService.service
        )
    )


def list_promotions(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    is_active: bool | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> tuple[list[Promotion], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")

    filters = []
    if search:
        search_term = f"%{search.strip()}%"
        filters.append(
            or_(
                Promotion.promo_name.ilike(search_term),
                Promotion.promo_code.ilike(search_term),
            )
        )
    if is_active is not None:
        filters.append(Promotion.is_active == is_active)
    if date_from is not None:
        filters.append(Promotion.end_date >= date_from)
    if date_to is not None:
        filters.append(Promotion.start_date <= date_to)

    count_statement = select(func.count(Promotion.id))
    statement = _promotion_query()
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    promotions = db.scalars(
        statement.order_by(Promotion.start_date.desc(), Promotion.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return promotions, total


def get_promotion(db: Session, promotion_id: int) -> Promotion | None:
    return db.scalar(
        _promotion_query().where(Promotion.id == promotion_id)
    )


def find_promotion_by_code(db: Session, promo_code: str) -> Promotion | None:
    return db.scalar(
        _promotion_query().where(
            func.lower(Promotion.promo_code) == promo_code.strip().lower()
        )
    )


def _get_eligible_services(
    db: Session,
    service_ids: list[int],
) -> list[Service]:
    if not service_ids:
        return []

    services = db.scalars(
        select(Service).where(Service.id.in_(service_ids))
    ).all()
    services_by_id = {service.id: service for service in services}
    if len(services_by_id) != len(service_ids):
        raise ResourceNotFound("One or more services were not found")
    if any(not service.is_active for service in services):
        raise ResourceConflict(
            "Inactive services cannot be linked to a promotion"
        )
    return [services_by_id[service_id] for service_id in service_ids]


def _validate_promotion_values(
    *,
    start_date: datetime,
    end_date: datetime,
    discount_type: DiscountType,
    discount_value: Decimal,
) -> None:
    if end_date <= start_date:
        raise InvalidResourceData("end_date must be later than start_date")
    if discount_value <= 0:
        raise InvalidResourceData("discount_value must be greater than zero")
    if discount_type == "PERCENTAGE" and discount_value > 100:
        raise InvalidResourceData("percentage discount_value cannot exceed 100")


def create_promotion(
    db: Session,
    payload: PromotionCreate,
    *,
    admin_id: int,
) -> Promotion:
    services = _get_eligible_services(db, payload.service_ids)
    promotion_values = payload.model_dump(exclude={"service_ids"})
    promotion = Promotion(
        **promotion_values,
        admin_id=admin_id,
        promotion_services=[
            PromotionService(service_id=service.id) for service in services
        ],
    )
    db.add(promotion)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Promotion conflicts with an existing record or database constraint"
        ) from exc

    created_promotion = get_promotion(db, promotion.id)
    if created_promotion is None:
        raise RuntimeError("Created promotion could not be reloaded")
    return created_promotion


def update_promotion(
    db: Session,
    promotion_id: int,
    payload: PromotionUpdate,
) -> Promotion | None:
    promotion = db.get(Promotion, promotion_id)
    if promotion is None:
        return None

    updates = payload.model_dump(exclude_unset=True)
    service_ids = updates.pop("service_ids", None)
    new_start_date = updates.get("start_date", promotion.start_date)
    new_end_date = updates.get("end_date", promotion.end_date)
    new_discount_type = updates.get("discount_type", promotion.discount_type)
    new_discount_value = updates.get("discount_value", promotion.discount_value)
    _validate_promotion_values(
        start_date=new_start_date,
        end_date=new_end_date,
        discount_type=new_discount_type,
        discount_value=new_discount_value,
    )

    services = (
        _get_eligible_services(db, service_ids)
        if service_ids is not None
        else None
    )
    for field, value in updates.items():
        setattr(promotion, field, value)
    if services is not None:
        db.execute(
            delete(PromotionService).where(
                PromotionService.promotion_id == promotion_id
            )
        )
        db.add_all(
            [
                PromotionService(
                    promotion_id=promotion_id,
                    service_id=service.id,
                )
                for service in services
            ]
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Promotion conflicts with an existing record or database constraint"
        ) from exc

    updated_promotion = get_promotion(db, promotion_id)
    if updated_promotion is None:
        raise RuntimeError("Updated promotion could not be reloaded")
    return updated_promotion


def delete_promotion(db: Session, promotion_id: int) -> bool | None:
    promotion = db.scalar(
        select(Promotion)
        .where(Promotion.id == promotion_id)
        .with_for_update()
    )
    if promotion is None:
        return None

    has_redemptions = db.scalar(
        select(PromoRedemption.id)
        .where(PromoRedemption.promotion_id == promotion_id)
        .limit(1)
    )
    if has_redemptions is not None:
        raise ResourceConflict(
            "Promotion cannot be deleted while redemption history exists"
        )

    db.execute(
        delete(PromotionService).where(
            PromotionService.promotion_id == promotion_id
        )
    )
    db.delete(promotion)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Promotion is referenced by existing records"
        ) from exc
    return True


def validate_promotion(
    db: Session,
    payload: PromotionValidationRequest,
    *,
    lock_rows: bool = False,
) -> PromotionValidationResponse:
    def locked(statement):
        # Locking reads see the latest committed rows, so concurrent
        # redemptions cannot both pass the usage-limit check.
        if not lock_rows:
            return statement
        return statement.with_for_update().execution_options(
            populate_existing=True
        )

    promotion = db.scalar(
        locked(
            select(Promotion)
            .where(Promotion.id == payload.promotion_id)
            .options(selectinload(Promotion.promotion_services))
        )
    )
    if promotion is None:
        raise ResourceNotFound("Promotion not found")

    order = db.scalar(
        locked(
            select(Order)
            .where(Order.id == payload.order_id)
            .options(selectinload(Order.details))
        )
    )
    if order is None:
        raise ResourceNotFound("Order not found")

    def invalid(reason: str) -> PromotionValidationResponse:
        return PromotionValidationResponse(
            valid=False,
            reason=reason,
            promotion_id=promotion.id,
            order_id=order.id,
            discount_preview=None,
        )

    if not promotion.is_active:
        return invalid("Promotion is inactive")
    if not promotion.start_date <= order.order_date <= promotion.end_date:
        return invalid("Order date is outside the promotion period")
    if order.subtotal < promotion.minimum_transaction:
        return invalid("Order subtotal does not meet the minimum transaction")

    existing_redemption = db.scalar(
        locked(
            select(PromoRedemption.id).where(
                PromoRedemption.order_id == order.id
            )
        )
    )
    if existing_redemption is not None:
        return invalid("Order already has a promotion redemption")

    if promotion.usage_limit is not None:
        redemption_count = len(
            db.scalars(
                locked(
                    select(PromoRedemption.id).where(
                        PromoRedemption.promotion_id == promotion.id
                    )
                )
            ).all()
        )
        if redemption_count >= promotion.usage_limit:
            return invalid("Promotion usage limit has been reached")

    eligible_service_ids = {
        promotion_service.service_id
        for promotion_service in promotion.promotion_services
    }
    if eligible_service_ids:
        eligible_details = [
            detail
            for detail in order.details
            if detail.service_id in eligible_service_ids
        ]
        if not eligible_details:
            return invalid("Order has no service eligible for this promotion")
        eligible_subtotal = sum(
            (detail.subtotal for detail in eligible_details),
            Decimal("0.00"),
        )
    else:
        eligible_subtotal = order.subtotal

    if promotion.discount_type == "PERCENTAGE":
        discount_amount = (
            eligible_subtotal * promotion.discount_value / Decimal("100")
        ).quantize(_CENT, rounding=ROUND_HALF_UP)
    else:
        discount_amount = min(promotion.discount_value, eligible_subtotal)
    if promotion.maximum_discount is not None:
        discount_amount = min(discount_amount, promotion.maximum_discount)

    return PromotionValidationResponse(
        valid=True,
        reason=None,
        promotion_id=promotion.id,
        order_id=order.id,
        discount_preview=PromotionDiscountPreview(
            discount_type=promotion.discount_type,
            discount_value=promotion.discount_value,
            eligible_subtotal=eligible_subtotal,
            maximum_discount=promotion.maximum_discount,
            discount_amount=discount_amount,
        ),
    )


def apply_promotion(
    db: Session,
    payload: PromotionValidationRequest,
) -> Order:
    """Redeem a promotion and store its discount on the order atomically."""
    try:
        result = validate_promotion(db, payload, lock_rows=True)
        if not result.valid or result.discount_preview is None:
            raise ResourceConflict(result.reason or "Promotion is not valid")

        order = db.get(Order, payload.order_id)
        if order is None:
            raise ResourceNotFound("Order not found")
        if order.status in {"Selesai", "Dibatalkan"}:
            raise ResourceConflict(
                "Promotions cannot be applied to completed or cancelled orders"
            )
        discount_amount = result.discount_preview.discount_amount
        new_total = order.subtotal - discount_amount
        total_paid = sum(
            db.scalars(
                select(Payment.amount)
                .where(
                    Payment.order_id == order.id,
                    Payment.payment_status == "BERHASIL",
                )
                .with_for_update()
            ).all(),
            Decimal("0.00"),
        )
        if total_paid > new_total:
            raise ResourceConflict(
                "Successful payments already exceed the discounted total"
            )

        order.discount_amount = discount_amount
        order.total_amount = new_total
        db.add(
            PromoRedemption(
                promotion_id=payload.promotion_id,
                order_id=order.id,
                discount_amount=discount_amount,
            )
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Order already has a promotion redemption"
        ) from exc
    except (ResourceConflict, ResourceNotFound):
        db.rollback()
        raise
    db.refresh(order)
    return order


def list_promotion_redemptions(
    db: Session,
    promotion_id: int,
    *,
    page: int,
    page_size: int,
) -> tuple[list[PromoRedemption], int] | None:
    if db.get(Promotion, promotion_id) is None:
        return None

    count_statement = select(func.count(PromoRedemption.id)).where(
        PromoRedemption.promotion_id == promotion_id
    )
    statement = (
        select(PromoRedemption)
        .where(PromoRedemption.promotion_id == promotion_id)
        .options(joinedload(PromoRedemption.order))
    )
    total = db.scalar(count_statement) or 0
    redemptions = db.scalars(
        statement.order_by(
            PromoRedemption.redeemed_at.desc(),
            PromoRedemption.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return redemptions, total
