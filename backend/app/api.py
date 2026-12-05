import io
import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import admin_user, current_user
from app.config import get_settings
from app.db import get_db
from app.models import Integration, OAuthConnection, SearchRecord, User
from app.modules.validation import normalize_email, normalize_phone
from app.modules.privacy import contains_personal_identifier, safe_target_label
from app.oauth import revoke_github_token
from app.queue import redis_connection, search_queue
from app.schemas import AdminUserUpdate, IntegrationUpdate, LoginRequest, RegisterRequest, SearchRequest, SearchView, TelegramClaimRequest, TelegramLinkRequest, TokenResponse, UserView
from app.security import create_access_token, decrypt_secret, encrypt_secret, hash_password, verify_password

log = logging.getLogger("openscope.api")
router = APIRouter(prefix="/api/v1")
SENSITIVE_MODULES = {"email_exposure", "breach_notification", "phone_directory", "image_reverse"}
SECRET_PROVIDERS = {"brave", "hibp", "tineye"}
INTEGRATIONS = ["brave", "hibp", "tineye", "playwright", "github"]


def token_response(user: User) -> TokenResponse:
    return TokenResponse(access_token=create_access_token(user.id, user.role), user=UserView.model_validate(user))


@router.post("/auth/register", response_model=TokenResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    email = str(payload.email).lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, password_hash=hash_password(payload.password), display_name=payload.display_name)
    db.add(user)
    db.commit()
    db.refresh(user)
    return token_response(user)


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.query(User).filter(func.lower(User.email) == str(payload.email).lower()).first()
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    if not user.is_active:
        raise HTTPException(403, "Account is disabled")
    return token_response(user)


@router.get("/users/me", response_model=UserView)
def me(user: User = Depends(current_user)) -> User:
    return user


@router.delete("/users/me")
async def delete_account(confirm: bool = Query(False), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if not confirm:
        raise HTTPException(400, "Set confirm=true to permanently delete the account and its data")
    github = db.query(OAuthConnection).filter_by(user_id=user.id, provider="github").first()
    github_revoked = None
    if github:
        try:
            await revoke_github_token(decrypt_secret(github.encrypted_access_token))
            github_revoked = True
        except Exception as exc:
            github_revoked = False
            log.warning("Account deletion could not confirm GitHub token revocation user_id=%s error_type=%s", user.id, type(exc).__name__)
    db.delete(user)
    db.commit()
    return {"deleted": True, "github_token_revoked": github_revoked}


@router.get("/users/me/telegram")
def telegram_link_status(user: User = Depends(current_user)) -> dict:
    return {"linked": user.telegram_user_id is not None}


@router.post("/users/me/telegram/link-code")
def create_telegram_link_code(user: User = Depends(current_user)) -> dict:
    if user.telegram_user_id is not None:
        raise HTTPException(409, "A Telegram account is already linked")
    code = secrets.token_hex(6).upper()
    digest = hashlib.sha256(code.encode("ascii")).hexdigest()
    redis_connection().setex(f"telegram:link:{digest}", 600, str(user.id))
    return {"code": code, "expires_in_seconds": 600}


@router.post("/searches", response_model=SearchView, status_code=202)
def create_search(payload: SearchRequest, user: User = Depends(current_user), db: Session = Depends(get_db)) -> SearchRecord:
    target = payload.target
    sensitive = payload.module in SENSITIVE_MODULES
    if payload.module == "email_exposure" or payload.module == "breach_notification":
        target = normalize_email(target)
    if payload.module == "phone_directory":
        target = normalize_phone(target)
    if sensitive and not payload.authorized_asset:
        raise HTTPException(400, "Confirm that this is your own account or a resource you are authorized to assess")
    is_personal_identifier = contains_personal_identifier(target)
    if is_personal_identifier and not payload.authorized_asset:
        raise HTTPException(400, "Email and phone searches require ownership or authorization confirmation")
    safe_label = safe_target_label(target, payload.module)
    ciphertext = None
    if sensitive or (is_personal_identifier and payload.authorized_asset):
        ciphertext = encrypt_secret(target)
    record = SearchRecord(user_id=user.id, module=payload.module, target_label=safe_label,
                          target_ciphertext=ciphertext, status="queued", results=[])
    db.add(record)
    db.commit()
    db.refresh(record)
    try:
        search_queue().enqueue("app.worker.run_search", str(record.id), job_timeout=300, result_ttl=86400, failure_ttl=86400)
    except Exception as exc:
        log.error("Could not enqueue search id=%s error_type=%s", record.id, type(exc).__name__)
        record.status = "failed"
        record.error_summary = "Background queue unavailable; try again later"
        record.completed_at = datetime.now(timezone.utc)
        record.target_ciphertext = None
        db.commit()
    db.refresh(record)
    return record


@router.get("/searches", response_model=list[SearchView])
def list_searches(user: User = Depends(current_user), db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> list[SearchRecord]:
    return db.query(SearchRecord).filter_by(user_id=user.id).order_by(SearchRecord.created_at.desc()).offset(offset).limit(limit).all()


def owned_search(search_id: UUID, user: User, db: Session) -> SearchRecord:
    record = db.query(SearchRecord).filter_by(id=search_id, user_id=user.id).first()
    if not record:
        raise HTTPException(404, "Search not found")
    return record


@router.get("/searches/{search_id}", response_model=SearchView)
def get_search(search_id: UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> SearchRecord:
    return owned_search(search_id, user, db)


@router.delete("/searches/{search_id}")
def delete_search(search_id: UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    record = owned_search(search_id, user, db)
    db.delete(record)
    db.commit()
    return {"deleted": True}


@router.get("/searches/{search_id}/report.json")
def export_json(search_id: UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    record = owned_search(search_id, user, db)
    payload = {"id": str(record.id), "module": record.module, "target": record.target_label, "status": record.status,
               "created_at": record.created_at.isoformat(), "completed_at": record.completed_at.isoformat() if record.completed_at else None,
               "results": record.results}
    return Response(json.dumps(payload, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="openscope-{record.id}.json"'})


@router.get("/searches/{search_id}/report.pdf")
def export_pdf(search_id: UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> StreamingResponse:
    record = owned_search(search_id, user, db)
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - inch
    pdf.setTitle(f"OpenScope report {record.id}")
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(inch, y, "OpenScope — Public Source Report")
    y -= 0.35 * inch
    pdf.setFont("Helvetica", 10)
    metadata = [f"Module: {record.module}", f"Target: {record.target_label}", f"Status: {record.status}", f"Observed: {record.created_at.isoformat()}"]
    for line in metadata:
        pdf.drawString(inch, y, line[:110])
        y -= 0.2 * inch
    y -= 0.2 * inch
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(inch, y, f"Findings ({len(record.results)})")
    y -= 0.25 * inch
    for item in record.results:
        lines = [item.get("title", item.get("message", "Finding")), f"Source: {item.get('source', '—')}",
                 f"URL: {item.get('url') or '—'}", f"Confidence: {item.get('confidence', '—')}",
                 "Evidence: " + json.dumps(item.get("evidence", {}), ensure_ascii=False)[:800]]
        pdf.setFont("Helvetica", 9)
        for line in lines:
            for section in [line[i:i + 105] for i in range(0, len(line), 105)]:
                if y < inch:
                    pdf.showPage()
                    y = height - inch
                    pdf.setFont("Helvetica", 9)
                pdf.drawString(inch, y, section.encode("latin-1", "replace").decode("latin-1"))
                y -= 0.17 * inch
        y -= 0.14 * inch
    pdf.save()
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="openscope-{record.id}.pdf"'})


@router.get("/integrations")
def list_integrations(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = {row.provider: row for row in db.query(Integration).all()}
    settings = get_settings()
    env_ready = {"brave": bool(settings.brave_search_api_key), "hibp": bool(settings.hibp_api_key), "tineye": bool(settings.tineye_api_key),
                 "playwright": True, "github": bool(settings.github_client_id and settings.github_client_secret)}
    output = []
    for provider in INTEGRATIONS:
        row = rows.get(provider)
        configured = env_ready.get(provider, False)
        if row:
            try:
                config = json.loads(decrypt_secret(row.encrypted_config))
                configured = configured or bool(config.get("secret")) or provider in {"playwright", "github"}
            except Exception:
                configured = False
        output.append({"provider": provider, "enabled": row.enabled if row else True, "configured": configured, "updated_at": row.updated_at if row else None})
    return output


@router.put("/admin/integrations/{provider}")
def update_integration(provider: str, payload: IntegrationUpdate, user: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    if provider not in INTEGRATIONS:
        raise HTTPException(404, "Unknown integration")
    row = db.query(Integration).filter_by(provider=provider).first()
    if not row:
        row = Integration(provider=provider, enabled=payload.enabled, encrypted_config=encrypt_secret(json.dumps({"secret": payload.secret or ""})), updated_by=user.id)
        db.add(row)
    else:
        row.enabled = payload.enabled
        if payload.secret is not None:
            row.encrypted_config = encrypt_secret(json.dumps({"secret": payload.secret}))
        row.updated_by = user.id
    db.commit()
    return {"provider": provider, "enabled": row.enabled, "configured": bool(payload.secret) or provider in {"playwright", "github"}}


@router.get("/admin/overview")
def admin_overview(user: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    return {"users": db.query(func.count(User.id)).scalar(), "searches": db.query(func.count(SearchRecord.id)).scalar(),
            "queued": db.query(func.count(SearchRecord.id)).filter(SearchRecord.status == "queued").scalar(),
            "failed": db.query(func.count(SearchRecord.id)).filter(SearchRecord.status == "failed").scalar()}


@router.get("/admin/users")
def admin_users(user: User = Depends(admin_user), db: Session = Depends(get_db)) -> list[dict]:
    return [{"id": str(x.id), "email": x.email, "display_name": x.display_name, "role": x.role, "is_active": x.is_active, "telegram_linked": x.telegram_user_id is not None, "created_at": x.created_at}
            for x in db.query(User).order_by(User.created_at.desc()).limit(500).all()]


@router.patch("/admin/users/{user_id}")
def update_admin_user(user_id: UUID, payload: AdminUserUpdate, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if payload.role is None and payload.is_active is None:
        raise HTTPException(400, "Provide role or is_active")
    demotes_admin = target.role == "admin" and payload.role == "user"
    disables_admin = target.role == "admin" and payload.is_active is False
    if target.id == admin.id and (demotes_admin or disables_admin):
        raise HTTPException(400, "You cannot disable or demote your own administrator account")
    if demotes_admin or disables_admin:
        remaining = db.query(func.count(User.id)).filter(User.role == "admin", User.is_active.is_(True), User.id != target.id).scalar()
        if not remaining:
            raise HTTPException(400, "The last active administrator cannot be disabled or demoted")
    if payload.role is not None:
        target.role = payload.role
    if payload.is_active is not None:
        target.is_active = payload.is_active
    db.commit()
    return {"id": str(target.id), "role": target.role, "is_active": target.is_active}


@router.post("/internal/telegram/users/resolve", response_model=TokenResponse)
def resolve_telegram_user(payload: TelegramLinkRequest, authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> TokenResponse:
    settings = get_settings()
    if not authorization or not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization.removeprefix("Bearer "), settings.internal_api_token):
        raise HTTPException(401, "Invalid internal bot credential")
    user = db.query(User).filter_by(telegram_user_id=payload.telegram_user_id).first()
    if not user:
        user = User(telegram_user_id=payload.telegram_user_id, display_name=payload.display_name)
        db.add(user)
        db.commit()
        db.refresh(user)
    elif payload.display_name and not user.display_name:
        user.display_name = payload.display_name[:120]
        db.commit()
        db.refresh(user)
    return token_response(user)


@router.post("/internal/telegram/link/claim")
def claim_telegram_link(payload: TelegramClaimRequest, authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    if not authorization or not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization.removeprefix("Bearer "), settings.internal_api_token):
        raise HTTPException(401, "Invalid internal bot credential")
    digest = hashlib.sha256(payload.code.upper().encode("ascii")).hexdigest()
    redis = redis_connection()
    owner_raw = redis.getdel(f"telegram:link:{digest}")
    if not owner_raw:
        raise HTTPException(400, "Link code is invalid, expired, or already used")
    owner = db.get(User, UUID(owner_raw.decode("ascii")))
    if not owner or not owner.is_active:
        raise HTTPException(404, "Account is unavailable")
    existing = db.query(User).filter_by(telegram_user_id=payload.telegram_user_id).first()
    if existing and existing.id != owner.id and existing.email:
        raise HTTPException(409, "This Telegram account is already linked to another OpenScope account")
    if owner.telegram_user_id not in {None, payload.telegram_user_id}:
        raise HTTPException(409, "This OpenScope account already has another Telegram account linked")
    if existing and existing.id != owner.id:
        db.query(SearchRecord).filter_by(user_id=existing.id).update({"user_id": owner.id}, synchronize_session=False)
        db.delete(existing)
    owner.telegram_user_id = payload.telegram_user_id
    if payload.display_name and not owner.display_name:
        owner.display_name = payload.display_name[:120]
    db.commit()
    return {"linked": True, "merged_searches": True}


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": get_settings().app_name, "time": datetime.now(timezone.utc).isoformat()}

