from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from redis import Redis
from sqlalchemy.orm import Session

from app.auth import current_user
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import OAuthConnection, User
from app.queue import redis_connection
from app.security import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/oauth", tags=["Sources & Integrations OAuth"])


async def revoke_github_token(access_token: str) -> None:
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(503, "GitHub OAuth credentials are not available to revoke this token")
    endpoint = f"https://api.github.com/applications/{settings.github_client_id}/grant"
    async with httpx.AsyncClient(timeout=12, trust_env=False, headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "OpenScope/0.1"}) as client:
        response = await client.delete(endpoint, auth=(settings.github_client_id, settings.github_client_secret), json={"access_token": access_token})
    if response.status_code not in {204, 404}:
        raise HTTPException(502, "GitHub did not confirm token revocation; retry disconnect")


@router.get("/connections")
def connections(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [{"provider": item.provider, "display_name": item.display_name, "connected": True, "updated_at": item.updated_at}
            for item in db.query(OAuthConnection).filter(OAuthConnection.user_id == user.id).all()]


@router.get("/connections/github/profile")
async def github_profile(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    connection = db.query(OAuthConnection).filter_by(user_id=user.id, provider="github").first()
    if not connection:
        raise HTTPException(404, "Connect your GitHub account first")
    token = decrypt_secret(connection.encrypted_access_token)
    async with httpx.AsyncClient(timeout=12, trust_env=False, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "OpenScope/0.1"}) as client:
        response = await client.get("https://api.github.com/user")
        response.raise_for_status()
        profile = response.json()
    return {"provider": "github", "login": profile.get("login"), "name": profile.get("name"), "profile_url": profile.get("html_url"),
            "public_repositories": profile.get("public_repos"), "followers": profile.get("followers"), "created_at": profile.get("created_at")}


@router.post("/github/start")
def github_start(user: User = Depends(current_user)) -> dict:
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(503, "GitHub OAuth is not configured by an administrator")
    from app.models import Integration
    with SessionLocal() as db:
        integration = db.query(Integration).filter_by(provider="github").first()
        if integration and not integration.enabled:
            raise HTTPException(503, "GitHub OAuth is disabled in Sources & Integrations")
    state = uuid4().hex
    redis: Redis = redis_connection()
    redis.setex(f"oauth:github:{state}", 600, str(user.id))
    callback = f"{settings.oauth_callback_base_url.rstrip('/')}/github/callback"
    url = "https://github.com/login/oauth/authorize?" + urlencode({
        "client_id": settings.github_client_id,
        "redirect_uri": callback,
        "scope": "read:user user:email",
        "state": state,
    })
    return {"authorize_url": url, "expires_in_seconds": 600}


@router.get("/github/callback")
async def github_callback(code: str = "", state: str = "", db: Session = Depends(get_db)) -> RedirectResponse:
    if not code or not state:
        raise HTTPException(400, "OAuth callback did not include a code and state")
    redis: Redis = redis_connection()
    user_id = redis.getdel(f"oauth:github:{state}")
    if not user_id:
        raise HTTPException(400, "OAuth state expired or was already used")
    settings = get_settings()
    callback = f"{settings.oauth_callback_base_url.rstrip('/')}/github/callback"
    async with httpx.AsyncClient(timeout=15, trust_env=False, headers={"Accept": "application/json", "User-Agent": "OpenScope/0.1"}) as client:
        token_response = await client.post("https://github.com/login/oauth/access_token", data={
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "code": code,
            "redirect_uri": callback,
            "state": state,
        })
        token_response.raise_for_status()
        token_data = token_response.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(400, "GitHub did not return an access token")
        profile_response = await client.get("https://api.github.com/user", headers={"Authorization": f"Bearer {access_token}", "X-GitHub-Api-Version": "2022-11-28"})
        profile_response.raise_for_status()
        profile = profile_response.json()
    owner_id = UUID(user_id.decode())
    connection = db.query(OAuthConnection).filter_by(user_id=owner_id, provider="github").first()
    if not connection:
        connection = OAuthConnection(user_id=owner_id, provider="github", provider_user_id=str(profile["id"]),
                                     display_name=profile.get("login", "GitHub"), encrypted_access_token=encrypt_secret(access_token),
                                     scopes=token_data.get("scope", "").split(","))
        db.add(connection)
    else:
        connection.provider_user_id = str(profile["id"])
        connection.display_name = profile.get("login", "GitHub")
        connection.encrypted_access_token = encrypt_secret(access_token)
        connection.scopes = token_data.get("scope", "").split(",")
    db.commit()
    return RedirectResponse("openscope://oauth/github?connected=true", status_code=303)


@router.delete("/connections/{provider}")
async def disconnect(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    item = db.query(OAuthConnection).filter_by(user_id=user.id, provider=provider.lower()).first()
    if not item:
        raise HTTPException(404, "Connection not found")
    if item.provider == "github":
        await revoke_github_token(decrypt_secret(item.encrypted_access_token))
    db.delete(item)
    db.commit()
    return {"disconnected": provider.lower(), "token_revoked": provider.lower() == "github"}

