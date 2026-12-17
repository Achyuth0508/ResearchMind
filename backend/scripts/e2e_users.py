"""Create/delete throwaway confirmed users for Playwright E2E tests.

Usage (from backend/):  python -m scripts.e2e_users create <out.json> | delete <in.json>
Uses the backend's own Settings; never prints keys. Only touches users it created
(emails are e2e-*@example.com) and their Storage objects.
"""
import json
import secrets
import sys
import urllib.request

from app.core.config import get_settings
from app.services.supabase import get_storage_client


def _autoconfirm() -> bool:
    s = get_settings()
    request = urllib.request.Request(f"{s.supabase_url}/auth/v1/settings", headers={"apikey": s.supabase_anon_key})
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - project URL from settings
        return bool(json.load(response).get("mailer_autoconfirm"))


def create(path: str) -> None:
    admin = get_storage_client().auth.admin
    users = []
    for label in ("alice", "bob"):
        email = f"e2e-{label}-{secrets.token_hex(4)}@example.com"
        password = secrets.token_urlsafe(18)
        user = admin.create_user(
            {"email": email, "password": password, "email_confirm": True, "user_metadata": {"display_name": f"E2E {label.title()}"}}
        ).user
        users.append({"id": user.id, "email": email, "password": password})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"users": users, "autoconfirm": _autoconfirm()}, handle)
    print(f"created {len(users)} e2e users")


def delete(path: str) -> None:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    client = get_storage_client()
    bucket = client.storage.from_(get_settings().supabase_storage_bucket)
    ids = [u["id"] for u in data["users"]]
    for user_id in ids:
        # Only ever delete accounts this script created.
        email = client.auth.admin.get_user_by_id(user_id).user.email or ""
        if not (email.startswith("e2e-") and email.endswith("@example.com")):
            raise SystemExit(f"refusing to delete non-e2e user {user_id}")
        objects = bucket.list(user_id) or []
        if objects:
            bucket.remove([f"{user_id}/{o['name']}" for o in objects])
        client.auth.admin.delete_user(user_id)
    for email in data.get("extra_emails", []):  # users registered through the UI
        for user in client.auth.admin.list_users(per_page=1000):
            if user.email == email and email.startswith("e2e-") and email.endswith("@example.com"):
                objects = bucket.list(user.id) or []
                if objects:
                    bucket.remove([f"{user.id}/{o['name']}" for o in objects])
                client.auth.admin.delete_user(user.id)
    print(f"deleted e2e users")


if __name__ == "__main__":
    {"create": create, "delete": delete}[sys.argv[1]](sys.argv[2])
