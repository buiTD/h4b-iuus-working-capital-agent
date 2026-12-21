"""Provision one workspace user in the configured application DB."""

from argparse import ArgumentParser
from getpass import getpass

from pydantic import ValidationError

from app.security.access import Credentials, access_store


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("role", choices=("rm", "reviewer", "admin"))
    args = parser.parse_args()
    password = getpass("Mật khẩu (ít nhất 12 ký tự): ")
    if len(password) < 12:
        parser.error("Mật khẩu phải có ít nhất 12 ký tự.")
    if password != getpass("Nhập lại mật khẩu: "):
        parser.error("Mật khẩu nhập lại không khớp.")
    try:
        credentials = Credentials(username=args.username, password=password)
    except ValidationError:
        parser.error("Tên tài khoản hoặc độ dài mật khẩu không hợp lệ.")
    if not access_store().create_user(credentials, args.role):
        parser.error("Tài khoản đã tồn tại.")
    print(f"Created {credentials.username.lower()} ({args.role}).")


if __name__ == "__main__":
    main()
