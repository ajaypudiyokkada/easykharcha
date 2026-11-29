"""Dev helper: set a new password for an existing SUPERUSER, by mobile number, and clear any login
lockout. Refuses a non-superuser (use the app's own Team > Reset PIN/password for those).

Run:  .venv\\Scripts\\python.exe scripts\\reset_password.py <mobile> <new-password>
Uses whatever database backend/.env / DATABASE_URL points at (SQLite by default). Never prints the
password."""

import os
import sys

BACKEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")


def main() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "--list-superusers":
        mobile = password = None
    elif len(sys.argv) in (3, 4):
        mobile, password = sys.argv[1], sys.argv[2]
    else:
        print("usage: reset_password.py <mobile> <new-password> [--create] | --list-superusers")
        return 2

    sys.path.insert(0, os.path.abspath(BACKEND_DIR))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from accounts.models import User

    if mobile is None:
        rows = User.objects.filter(is_superuser=True).values_list("mobile", "name", "is_active")
        for m, name, active in rows:
            print(f"{m[:2]}******{m[-2:]}  {name!r}  active={active}")
        print(f"{len(rows)} superuser(s); {User.objects.count()} user(s) total.")
        return 0

    create = len(sys.argv) == 4 and sys.argv[3] == "--create"
    user = User.objects.filter(mobile=mobile).first()
    if user is None and create:
        User.objects.create_superuser(mobile, name="Admin", password=password)
        print(f"Created superuser {mobile}.")
        return 0
    if user is None:
        print(f"No user with mobile {mobile}.")
        return 1
    if not user.is_superuser:
        print(f"User {mobile} is not a superuser; nothing changed.")
        return 1

    user.set_password(password)
    user.uses_pin = False
    user.must_change_password = False
    user.failed_login_count = 0
    user.locked_until = None
    user.save(
        update_fields=[
            "password",
            "uses_pin",
            "must_change_password",
            "failed_login_count",
            "locked_until",
        ]
    )
    print(f"Password reset for superuser {mobile} (lockout cleared).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
