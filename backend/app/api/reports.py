from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.schemas.report import DashboardResponse
from app.services.errors import InvalidResourceData
from app.services.report_service import get_dashboard


router = APIRouter(
    prefix="/api/v1/reports",
    tags=["reports"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("/dashboard", response_model=DashboardResponse)
def read_dashboard(
    date_from: date | None = Query(
        default=None, description="Default: awal bulan dari date_to"
    ),
    date_to: date | None = Query(default=None, description="Default: hari ini"),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    period_end = date_to or date.today()
    try:
        return get_dashboard(
            db,
            date_from=date_from or period_end.replace(day=1),
            date_to=period_end,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
