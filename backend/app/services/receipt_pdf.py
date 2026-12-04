from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus.doctemplate import LayoutError
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.models import Order


_CENT = Decimal("0.01")
_TABLE_WIDTHS = [205, 60, 110, 110]


class ReceiptPdfError(Exception):
    """Raised when receipt PDF rendering fails."""


def _format_idr(amount: Decimal) -> str:
    rounded = amount.quantize(_CENT, rounding=ROUND_HALF_UP)
    sign = "-" if rounded < 0 else ""
    integer, fraction = f"{abs(rounded):,.2f}".split(".")
    return f"{sign}Rp {integer.replace(',', '.')},{fraction}"


def _format_decimal(amount: Decimal) -> str:
    integer, fraction = f"{amount:,.2f}".split(".")
    return f"{integer.replace(',', '.')},{fraction}"


def _paragraph(value: object, style: ParagraphStyle) -> Paragraph:
    text = escape(str(value)).replace("\n", "<br/>")
    return Paragraph(text, style)


def _format_datetime(value: datetime) -> str:
    return value.strftime("%d-%m-%Y %H:%M")


def generate_receipt_pdf(
    *,
    receipt_number: str,
    generated_at: datetime,
    order: Order,
    total_paid: Decimal,
    remaining_balance: Decimal,
) -> bytes:
    buffer = BytesIO()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReceiptTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=22,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#17324D"),
    )
    section_style = ParagraphStyle(
        "ReceiptSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#17324D"),
        spaceBefore=5,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "ReceiptBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
    )
    right_style = ParagraphStyle(
        "ReceiptRight",
        parent=body_style,
        alignment=TA_RIGHT,
    )
    header_style = ParagraphStyle(
        "ReceiptTableHeader",
        parent=body_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )

    content = [
        _paragraph("BUKTI TRANSAKSI", title_style),
        Spacer(1, 5 * mm),
        _paragraph(f"Nomor receipt: {receipt_number}", body_style),
        _paragraph(
            f"Tanggal penerbitan: {_format_datetime(generated_at)}",
            body_style,
        ),
        _paragraph(f"Kode pesanan: {order.order_code}", body_style),
        _paragraph(f"Tanggal pesanan: {_format_datetime(order.order_date)}", body_style),
        _paragraph(f"Status pesanan: {order.status}", body_style),
        _paragraph(f"Pelanggan: {order.customer.name}", body_style),
        _paragraph(
            f"Telepon: {order.customer.phone or '-'}",
            body_style,
        ),
        Spacer(1, 4 * mm),
        _paragraph("Rincian layanan", section_style),
    ]

    item_rows = [
        [
            _paragraph("Layanan", header_style),
            _paragraph("Kuantitas", header_style),
            _paragraph("Harga satuan", header_style),
            _paragraph("Subtotal", header_style),
        ]
    ]
    for detail in sorted(order.details, key=lambda row: row.id or 0):
        service_name = detail.service.service_name
        if detail.description:
            service_name = f"{service_name} - {detail.description}"
        item_rows.append(
            [
                _paragraph(service_name, body_style),
                _paragraph(_format_decimal(detail.quantity), right_style),
                _paragraph(_format_idr(detail.unit_price), right_style),
                _paragraph(_format_idr(detail.subtotal), right_style),
            ]
        )
    if len(item_rows) == 1:
        item_rows.append(
            [_paragraph("Tidak ada detail layanan", body_style), "", "", ""]
        )

    item_table = LongTable(
        item_rows,
        colWidths=_TABLE_WIDTHS,
        repeatRows=1,
        hAlign="LEFT",
    )
    item_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#315B7D")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C7D0D9")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    content.extend([item_table, Spacer(1, 4 * mm)])
    summary_rows = [
        [
            _paragraph("Subtotal pesanan", body_style),
            _paragraph(_format_idr(order.subtotal), right_style),
        ],
        [
            _paragraph("Diskon", body_style),
            _paragraph(_format_idr(order.discount_amount), right_style),
        ],
        [
            _paragraph("Total tagihan", body_style),
            _paragraph(_format_idr(order.total_amount), right_style),
        ],
    ]
    if order.promo_redemption is not None:
        promo_code = order.promo_redemption.promotion.promo_code
        summary_rows.insert(
            1,
            [_paragraph(f"Promosi: {promo_code}", body_style), ""],
        )
    summary = Table(summary_rows, colWidths=[300, 185], hAlign="LEFT")
    summary.setStyle(
        TableStyle(
            [
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, -1), (-1, -1), 0.6, colors.HexColor("#9AA8B5")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    content.extend(
        [
            summary,
            Spacer(1, 4 * mm),
            _paragraph("Riwayat pembayaran", section_style),
        ]
    )

    payment_rows = [
        [
            _paragraph("Tanggal", header_style),
            _paragraph("Nominal", header_style),
            _paragraph("Metode", header_style),
            _paragraph("Status", header_style),
        ]
    ]
    for payment in sorted(
        order.payments,
        key=lambda row: (row.payment_date, row.id or 0),
    ):
        payment_rows.append(
            [
                _paragraph(_format_datetime(payment.payment_date), body_style),
                _paragraph(_format_idr(payment.amount), right_style),
                _paragraph(payment.payment_method, body_style),
                _paragraph(payment.payment_status, body_style),
            ]
        )
    if len(payment_rows) == 1:
        payment_rows.append(
            [_paragraph("Belum ada pembayaran", body_style), "", "", ""]
        )

    payment_table = LongTable(
        payment_rows,
        colWidths=[125, 100, 120, 140],
        repeatRows=1,
        hAlign="LEFT",
    )
    payment_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#315B7D")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C7D0D9")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 1), (1, -1), "RIGHT"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    content.extend(
        [
            payment_table,
            Spacer(1, 4 * mm),
            _paragraph(
                f"Total pembayaran berhasil: {_format_idr(total_paid)}",
                body_style,
            ),
            _paragraph(
                f"Sisa tagihan: {_format_idr(remaining_balance)}",
                body_style,
            ),
        ]
    )

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Receipt {receipt_number}",
        pageCompression=0,
    )
    try:
        document.build(content)
    except (LayoutError, OSError, UnicodeError, ValueError) as exc:
        raise ReceiptPdfError("Unable to render receipt PDF") from exc
    pdf_bytes = buffer.getvalue()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ReceiptPdfError("ReportLab did not produce a valid PDF")
    return pdf_bytes
