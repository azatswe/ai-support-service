import uuid
from typing import Annotated

import jwt

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User, UserRole
from app.mfa import consume_recovery_code, decrypt_secret, encrypt_secret, generate_recovery_codes, generate_secret, provisioning_uri, verify_totp
from app.schemas import LoginInput, MfaCodeInput, UserCreate, UserOut
from app.security import CSRF_COOKIE, JWT_ALGORITHM, JWT_AUDIENCE, JWT_ISSUER, JWT_PUBLIC_KEY, SESSION_COOKIE, create_mfa_challenge, create_session, csrf_token, current_user, hash_password, require_csrf, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
MFA_CHALLENGE_COOKIE = "admin_mfa_challenge"


def set_session(response: Response, user: User, *, mfa_verified: bool = False) -> None:
    response.set_cookie(SESSION_COOKIE, create_session(user, mfa_verified=mfa_verified), httponly=True, secure=settings.cookie_secure, samesite="strict", path="/", domain=settings.cookie_domain or None, max_age=8 * 60 * 60)


def set_mfa_challenge(response: Response, user: User, *, setup_required: bool) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, httponly=True, samesite="strict")
    response.set_cookie(MFA_CHALLENGE_COOKIE, create_mfa_challenge(user, setup_required=setup_required), httponly=True, secure=settings.cookie_secure, samesite="strict", path="/api/auth/admin/mfa", domain=settings.cookie_domain or None, max_age=5 * 60)


def clear_mfa_challenge(response: Response) -> None:
    response.delete_cookie(MFA_CHALLENGE_COOKIE, path="/api/auth/admin/mfa", domain=settings.cookie_domain or None, secure=settings.cookie_secure, httponly=True, samesite="strict")


def challenge_user(request: Request, db: Session, *, setup_required: bool) -> User:
    token = request.cookies.get(MFA_CHALLENGE_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Administrator verification required")
    try:
        payload = jwt.decode(token, JWT_PUBLIC_KEY, algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER, audience=JWT_AUDIENCE, options={"require": ["sub", "iat", "exp", "iss", "aud"]})
        if payload.get("purpose") != "admin_mfa" or payload.get("setup") is not setup_required:
            raise ValueError
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Administrator verification expired") from None
    user = db.get(User, user_id)
    if not user or not user.is_active or user.role != UserRole.admin:
        raise HTTPException(status_code=401, detail="Account unavailable")
    if user.mfa_enabled == setup_required:
        raise HTTPException(status_code=401, detail="Administrator verification state changed")
    return user


@router.get("/csrf")
def issue_csrf(response: Response):
    token = csrf_token()
    response.set_cookie(CSRF_COOKIE, token, httponly=False, secure=settings.cookie_secure, samesite="strict", path="/", domain=settings.cookie_domain or None, max_age=8 * 60 * 60)
    return {"csrf_token": token}


@router.post("/register", response_model=UserOut, status_code=201, dependencies=[Depends(require_csrf)])
def register(data: UserCreate, response: Response, db: Annotated[Session, Depends(get_db)]):
    email = str(data.email).strip().lower()
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank")
    user = User(email=email, name=name, telegram_username=data.telegram_username, password_hash=hash_password(data.password), role=UserRole.customer)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with these details already exists") from None
    db.refresh(user)
    set_session(response, user)
    return user


@router.post("/login", dependencies=[Depends(require_csrf)])
def login(data: LoginInput, response: Response, db: Annotated[Session, Depends(get_db)]):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.role == UserRole.admin:
        set_mfa_challenge(response, user, setup_required=not user.mfa_enabled)
        return {"mfa_required": True, "setup_required": not user.mfa_enabled}
    clear_mfa_challenge(response)
    set_session(response, user)
    return user


@router.post("/admin/mfa/setup", dependencies=[Depends(require_csrf)])
def setup_admin_mfa(request: Request, db: Annotated[Session, Depends(get_db)]):
    user = challenge_user(request, db, setup_required=True)
    secret = generate_secret()
    user.mfa_secret_encrypted = encrypt_secret(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": provisioning_uri(secret, user.email)}


@router.get("/admin/mfa/challenge")
def get_admin_mfa_challenge(request: Request, db: Annotated[Session, Depends(get_db)]):
    try:
        challenge_user(request, db, setup_required=True)
        return {"setup_required": True}
    except HTTPException as error:
        if error.status_code != 401:
            raise
    challenge_user(request, db, setup_required=False)
    return {"setup_required": False}


@router.post("/admin/mfa/verify-setup", dependencies=[Depends(require_csrf)])
def verify_admin_mfa_setup(data: MfaCodeInput, request: Request, response: Response, db: Annotated[Session, Depends(get_db)]):
    user = challenge_user(request, db, setup_required=True)
    if not user.mfa_secret_encrypted:
        raise HTTPException(status_code=409, detail="Start MFA setup first")
    secret = decrypt_secret(user.mfa_secret_encrypted)
    counter = verify_totp(secret, data.code, user.mfa_last_counter)
    if counter is None:
        raise HTTPException(status_code=401, detail="Invalid or already used verification code")
    codes, hashes = generate_recovery_codes()
    result = db.execute(update(User).where(User.id == user.id, User.mfa_enabled.is_(False), User.mfa_secret_encrypted == user.mfa_secret_encrypted, (User.mfa_last_counter.is_(None) | (User.mfa_last_counter < counter))).values(mfa_enabled=True, mfa_recovery_hashes=hashes, mfa_last_counter=counter))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=401, detail="Invalid or already used verification code")
    db.commit()
    db.refresh(user)
    clear_mfa_challenge(response)
    set_session(response, user, mfa_verified=True)
    return {"user": UserOut.model_validate(user), "recovery_codes": codes}


@router.post("/admin/mfa/verify", dependencies=[Depends(require_csrf)])
def verify_admin_mfa(data: MfaCodeInput, request: Request, response: Response, db: Annotated[Session, Depends(get_db)]):
    user = challenge_user(request, db, setup_required=False)
    if not user.mfa_secret_encrypted:
        raise HTTPException(status_code=401, detail="Administrator MFA is unavailable")
    if len(data.code) == 6 and data.code.isascii() and data.code.isdigit():
        counter = verify_totp(decrypt_secret(user.mfa_secret_encrypted), data.code, user.mfa_last_counter)
        if counter is None:
            raise HTTPException(status_code=401, detail="Invalid or already used verification code")
        result = db.execute(update(User).where(User.id == user.id, (User.mfa_last_counter.is_(None) | (User.mfa_last_counter < counter))).values(mfa_last_counter=counter))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=401, detail="Invalid or already used verification code")
    else:
        consumed = consume_recovery_code(user.mfa_recovery_hashes, data.code)
        if not consumed:
            raise HTTPException(status_code=401, detail="Invalid or already used verification code")
        previous, remaining = consumed
        result = db.execute(update(User).where(User.id == user.id, User.mfa_recovery_hashes == previous).values(mfa_recovery_hashes=remaining))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=401, detail="Invalid or already used verification code")
    db.commit()
    clear_mfa_challenge(response)
    set_session(response, user, mfa_verified=True)
    return UserOut.model_validate(user)


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, samesite="strict")
    clear_mfa_challenge(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: Annotated[User, Depends(current_user)]):
    return user
