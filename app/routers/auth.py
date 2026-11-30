from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User, UserRole
from app.schemas import LoginInput, UserCreate, UserOut
from app.security import CSRF_COOKIE, SESSION_COOKIE, create_session, csrf_token, current_user, hash_password, require_csrf, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def set_session(response: Response, user: User) -> None:
    response.set_cookie(SESSION_COOKIE, create_session(user), httponly=True, secure=settings.cookie_secure, samesite="strict", path="/", domain=settings.cookie_domain or None, max_age=8 * 60 * 60)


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


@router.post("/login", response_model=UserOut, dependencies=[Depends(require_csrf)])
def login(data: LoginInput, response: Response, db: Annotated[Session, Depends(get_db)]):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    set_session(response, user)
    return user


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, samesite="strict")
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: Annotated[User, Depends(current_user)]):
    return user
