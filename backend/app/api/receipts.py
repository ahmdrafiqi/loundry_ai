from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.schemas import PaginatedResponse
from app.schemas.receipt import ReceiptWithOrderResponse
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.receipt_pdf import ReceiptPdfError
from app.services.receipt_service import (
    ReceiptPersistenceError,
    ReceiptStorageError,
    create_order_receipt,
    get_receipt,
    get_receipt_pdf_path,
    list_receipts,
)


router = APIRouter(
    prefix="/api/v1",
    tags=["receipts"],
    dependencies=[Depends(get_current_admin)],
)


@router.post(
    "/orders/{order_id}/receipt",
    response_model=ReceiptWithOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_receipt(
    order_id: int,
    db: Session = Depends(get_db),
) -> ReceiptWithOrderResponse:
    try:
        receipt = create_order_receipt(db, order_id)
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
    except ReceiptPdfError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Receipt PDF could not be generated",
        ) from exc
    except ReceiptStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Receipt PDF storage operation failed",
        ) from exc
    except ReceiptPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Receipt metadata could not be saved",
        ) from exc
    return ReceiptWithOrderResponse.model_validate(receipt)


@router.get(
    "/receipts",
    response_model=PaginatedResponse[ReceiptWithOrderResponse],
)
def read_receipts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=100),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    db: Session = Depends(get_db),
) -> PaginatedResponse[ReceiptWithOrderResponse]:
    try:
        receipts, total = list_receipts(
            db,
            page=page,
            page_size=page_size,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return PaginatedResponse[ReceiptWithOrderResponse](
        items=[
            ReceiptWithOrderResponse.model_validate(receipt)
            for receipt in receipts
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/receipts/{receipt_id}",
    response_model=ReceiptWithOrderResponse,
)
def read_receipt(
    receipt_id: int,
    db: Session = Depends(get_db),
) -> ReceiptWithOrderResponse:
    receipt = get_receipt(db, receipt_id)
    if receipt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Receipt not found",
        )
    return ReceiptWithOrderResponse.model_validate(receipt)


@router.get("/receipts/{receipt_id}/download")
def download_receipt(
    receipt_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    try:
        receipt_and_path = get_receipt_pdf_path(db, receipt_id)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if receipt_and_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Receipt not found",
        )

    receipt, file_path = receipt_and_path
    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        filename=f"receipt-{receipt.id}.pdf",
    )
