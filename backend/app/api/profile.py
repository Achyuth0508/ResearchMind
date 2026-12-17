from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentContext, commit_or_500
from app.models.profile import Profile
from app.schemas import ProfileResponse, ProfileUpdate

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _load(ctx: CurrentContext) -> Profile:
    profile = ctx.db.get(Profile, ctx.user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found.")
    return profile


def _response(ctx: CurrentContext, profile: Profile) -> ProfileResponse:
    return ProfileResponse(
        id=profile.id,
        email=ctx.user.email,
        display_name=profile.display_name,
        created_at=profile.created_at,
    )


@router.get("", response_model=ProfileResponse)
def get_profile(ctx: CurrentContext) -> ProfileResponse:
    return _response(ctx, _load(ctx))


@router.patch("", response_model=ProfileResponse)
def update_profile(payload: ProfileUpdate, ctx: CurrentContext) -> ProfileResponse:
    profile = _load(ctx)
    profile.display_name = payload.display_name
    commit_or_500(ctx, "Could not update profile.")
    return _response(ctx, profile)
