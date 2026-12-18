"""Slash commands that work without the AI service."""

from app.schemas.telegram_intent import IntentEntities, TelegramIntentResult


HELP_TEXT = """Saya membantu mengelola laundry lewat chat. Tulis dengan bahasa biasa, contohnya:

Pelanggan
- tambah pelanggan Budi nomor 08123456789
- ubah nomor Budi jadi 08987654321
- cari pelanggan Budi

Pesanan
- buat pesanan Budi cuci kering 3 kg
- pesanan yang siap diambil
- pesanan Budi sudah selesai

Pembayaran dan nota
- Budi bayar 50rb pakai QRIS
- berapa sisa tagihan Budi
- batalkan pembayaran ID 5
- buat nota pesanan Budi

Layanan
- tambah layanan Cuci Karpet 15rb per meter
- ubah harga Cuci Kering jadi 6000

Pengeluaran
- catat pengeluaran beli deterjen 85rb kategori Bahan Baku
- pengeluaran minggu ini

Promo
- buat promo HEMAT10 diskon 10 persen sampai 31 Desember 2026
- pakai promo HEMAT10 untuk pesanan Budi

Laporan
- laba bulan ini
- pemasukan hari ini

Perintah cepat:
/layanan - daftar layanan
/pesanan - pesanan terbaru
/promo - promosi aktif
/laporan - laba bulan ini
/batal - batalkan tindakan yang sedang berjalan
/bantuan - tampilkan bantuan ini

Setiap perubahan data selalu saya tampilkan dulu dan baru disimpan setelah Anda menjawab Ya."""

HELP_COMMANDS = frozenset({"/start", "/help", "/bantuan", "/menu"})
CANCEL_COMMAND = "/batal"
INTENT_COMMANDS: dict[str, TelegramIntentResult] = {
    "/layanan": TelegramIntentResult(intent="list_services"),
    "/pesanan": TelegramIntentResult(intent="search_order"),
    "/promo": TelegramIntentResult(intent="list_promotions"),
    "/laporan": TelegramIntentResult(
        intent="get_profit_summary",
        entities=IntentEntities(period="this_month"),
    ),
}


def parse_command(text: str) -> str | None:
    """Return the normalized command, ignoring arguments and the bot name."""
    if not text.startswith("/"):
        return None
    return text.split(maxsplit=1)[0].split("@", 1)[0].casefold()
