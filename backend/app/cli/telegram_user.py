"""Manage which Telegram accounts may operate the laundry bot.

Examples (run from the ``backend`` folder):
    python -m app.cli.telegram_user add 123456789 "Nama Pengelola"
    python -m app.cli.telegram_user list
    python -m app.cli.telegram_user deactivate 123456789
"""

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.database.session import SessionLocal
from app.services.telegram_user_service import (
    deactivate_telegram_user,
    list_telegram_users,
    register_telegram_user,
)


def _telegram_id(value: str) -> int:
    telegram_id = int(value)
    if telegram_id <= 0:
        raise ValueError("Telegram ID must be positive")
    return telegram_id


def _full_name(value: str) -> str:
    name = value.strip()
    if not name or len(name) > 150:
        raise ValueError("Name must contain 1-150 characters")
    return name


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.telegram_user",
        description="Kelola akun Telegram yang boleh memakai bot.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="izinkan atau aktifkan kembali akun")
    add.add_argument("telegram_id", type=_telegram_id)
    add.add_argument("full_name", type=_full_name)
    deactivate = commands.add_parser("deactivate", help="cabut akses akun")
    deactivate.add_argument("telegram_id", type=_telegram_id)
    commands.add_parser("list", help="tampilkan semua akun")
    return parser


def main(argv: list[str] | None = None, session_factory=SessionLocal) -> int:
    args = build_parser().parse_args(argv)
    try:
        with session_factory() as db:
            if args.command == "add":
                user = register_telegram_user(
                    db,
                    telegram_id=args.telegram_id,
                    full_name=args.full_name,
                )
                print(f"Akun {user.telegram_id} ({user.full_name}) aktif.")
                return 0
            if args.command == "deactivate":
                if not deactivate_telegram_user(db, args.telegram_id):
                    print("Akun aktif tidak ditemukan.", file=sys.stderr)
                    return 1
                print(f"Akses akun {args.telegram_id} dicabut.")
                return 0
            users = list_telegram_users(db)
            if not users:
                print("Belum ada akun Telegram terdaftar.")
            for user in users:
                state = "aktif" if user.is_active else "nonaktif"
                print(f"{user.telegram_id}\t{user.full_name}\t{state}")
            return 0
    except SQLAlchemyError:
        print("Operasi database gagal; periksa DATABASE_URL.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
