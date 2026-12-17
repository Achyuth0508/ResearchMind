from functools import lru_cache

from fastapi import HTTPException, status
from supabase import Client, create_client

from app.core.config import get_settings


@lru_cache
def get_storage_client() -> Client:
    settings = get_settings()
    if not settings.storage_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase Storage is not configured.",
        )
    return create_client(settings.supabase_url, settings.supabase_service_role_key)


def owned_storage_path(owner_user_id: object, document_id: object, storage_path: str) -> str:
    """Return storage_path only if it is the canonical `{owner}/{document}.pdf` location.

    The service-role key bypasses Storage policies, so never trust a path read from the DB
    without checking it belongs to the verified owner.
    """
    if storage_path != f"{owner_user_id}/{document_id}.pdf":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return storage_path
