"""Authentication use cases with explicit transaction and MFA replay boundaries."""

from uuid import UUID

from app.domain.errors import (
    Conflict,
    InvalidOperation,
    PersistenceConflict,
    Unauthorized,
)
from app.domain.records import Account
from app.domain.types import UserRole
from app.services.ports.accounts import AccountWork, MultiFactor, Passwords
from app.services.transaction import transaction


class AuthService:
    """Coordinate account creation and MFA without HTTP, ORM or crypto dependencies."""

    def __init__(self, work: AccountWork, passwords: Passwords, mfa: MultiFactor):
        self.work, self.passwords, self.mfa = work, passwords, mfa

    def register(
        self, email: str, name: str, password: str, telegram_username: str | None
    ) -> Account:
        """Create a customer atomically; the transport chooses how to establish a session."""
        name = name.strip()
        if not name:
            raise InvalidOperation("Name cannot be blank")
        try:
            with transaction(self.work):
                user = self.work.accounts.create(
                    email=email.strip().lower(),
                    name=name,
                    telegram_username=telegram_username,
                    password_hash=self.passwords.hash(password),
                    role=UserRole.customer,
                )
        except PersistenceConflict:
            raise Conflict("An account with these details already exists") from None
        return self.work.accounts.refreshed(user.id)

    def login(self, email: str, password: str) -> Account:
        """Authenticate credentials and return an internal account snapshot to the caller."""
        user = self.work.accounts.by_email(email.strip().lower())
        if (
            not user
            or not user.is_active
            or not self.passwords.verify(password, user.password_hash)
        ):
            raise Unauthorized("Invalid email or password")
        return user

    def authenticated(self, user_id: UUID, mfa_verified: bool) -> Account:
        """Resolve current database permissions rather than trusting token role claims."""
        user = self.work.accounts.get(user_id)
        if not user or not user.is_active:
            raise Unauthorized("Account unavailable")
        if user.role == UserRole.admin and not mfa_verified:
            raise Unauthorized("Administrator MFA required")
        return user

    def challenge_user(self, user_id: UUID, *, setup_required: bool) -> Account:
        """Require an active administrator in the signed challenge enrollment state."""
        user = self.work.accounts.get(user_id)
        if not user or not user.is_active or user.role != UserRole.admin:
            raise Unauthorized("Account unavailable")
        if user.mfa_enabled == setup_required:
            raise Unauthorized("Administrator verification state changed")
        return user

    def setup_mfa(self, user: Account) -> dict[str, str]:
        """Store an enrollment secret for a previously validated setup challenge."""
        secret = self.mfa.generate_secret()
        with transaction(self.work):
            self.work.accounts.save(
                user.id, {"mfa_secret_encrypted": self.mfa.encrypt_secret(secret)}
            )
        return {
            "secret": secret,
            "otpauth_uri": self.mfa.provisioning_uri(secret, user.email),
        }

    def verify_setup(self, user: Account, code: str) -> tuple[Account, list[str]]:
        """Atomically enable the observed secret and consume the enrollment counter."""
        if not user.mfa_secret_encrypted:
            raise Conflict("Start MFA setup first")
        secret = self.mfa.decrypt_secret(user.mfa_secret_encrypted)
        counter = self.mfa.verify_totp(secret, code, user.mfa_last_counter)
        if counter is None:
            raise Unauthorized("Invalid or already used verification code")
        codes, hashes = self.mfa.generate_recovery_codes()
        with transaction(self.work):
            if not self.work.accounts.complete_mfa_setup(user, counter, hashes):
                raise Unauthorized("Invalid or already used verification code")
        return self.work.accounts.refreshed(user.id), codes

    def verify_mfa(self, user: Account, code: str) -> Account:
        """Consume one proof for a previously validated enrolled administrator."""
        if not user.mfa_secret_encrypted:
            raise Unauthorized("Administrator MFA is unavailable")
        with transaction(self.work):
            if len(code) == 6 and code.isascii() and code.isdigit():
                counter = self.mfa.verify_totp(
                    self.mfa.decrypt_secret(user.mfa_secret_encrypted),
                    code,
                    user.mfa_last_counter,
                )
                if counter is None or not self.work.accounts.advance_mfa_counter(
                    user.id, counter
                ):
                    raise Unauthorized("Invalid or already used verification code")
            else:
                consumed = self.mfa.consume_recovery_code(
                    user.mfa_recovery_hashes, code
                )
                if not consumed or not self.work.accounts.consume_recovery_hash(
                    user.id, *consumed
                ):
                    raise Unauthorized("Invalid or already used verification code")
        return user
