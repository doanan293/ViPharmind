"""Account use cases over one-time codes: verification, password reset, phone sign-in."""

import hmac
import logging
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel

from pharma_agent.application.account.errors import (
    AccountDisabled,
    AccountNotFound,
    CurrentPasswordInvalid,
    DeliveryFailed,
    EmailAlreadyUsed,
    InvalidCode,
    InvalidCredentials,
    LastSignInMethod,
    PasswordInvalid,
    PhoneAlreadyUsed,
    PhoneCountryNotAllowed,
    PhoneNumberInvalid,
    PhoneSignInDisabled,
    RateLimited,
    SessionNotFound,
)
from pharma_agent.application.account.messages import (
    Locale,
    code_email,
    code_sms,
    email_changed_notice,
)
from pharma_agent.application.errors import InvalidInput
from pharma_agent.application.shared.limits import HOUR, Limit, LimitSlots
from pharma_agent.domain.access.models import Role
from pharma_agent.domain.account.codes import (
    CODE_TTL,
    code_digest,
    code_matches,
    generate_code,
)
from pharma_agent.domain.account.models import (
    CHANNEL_BY_PURPOSE,
    AccountConflict,
    AccountUser,
    Channel,
    OneTimeCode,
    OtpPurpose,
    SignInMethod,
    normalize_email,
    session_id_of,
)
from pharma_agent.domain.account.passwords import password_problem
from pharma_agent.domain.account.phone import InvalidPhoneNumber, normalize_phone
from pharma_agent.domain.account.ports import (
    AccountRepository,
    DeliveryError,
    EmailSender,
    OneTimeCodeStore,
    PasswordHasher,
    RateLimiter,
    SessionStore,
    SmsSender,
)
from pharma_agent.domain.organizations.models import Organization
from pharma_agent.domain.organizations.ports import MembershipLookup
from pharma_agent.domain.shared.clock import Clock

logger = logging.getLogger(__name__)


class MembershipView(BaseModel):
    """One organization the user belongs to, with their role in it."""

    organization_id: uuid.UUID
    name: str
    role: Role


class AccountView(BaseModel):
    """The signed-in user's account as returned to the client."""

    id: uuid.UUID
    email: str | None
    phone_number: str | None
    display_name: str
    is_active: bool
    is_superadmin: bool
    is_verified: bool
    email_verified: bool
    phone_verified: bool
    password_set: bool
    google_linked: bool
    memberships: list[MembershipView] = []
    phone_sign_in_enabled: bool = True
    google_sign_in_enabled: bool = False

    @classmethod
    def of(
        cls,
        user: AccountUser,
        *,
        memberships: Sequence[tuple[Organization, Role]] = (),
        phone_sign_in_enabled: bool = True,
        google_sign_in_enabled: bool = False,
    ) -> "AccountView":
        """Build the view of an account; the sign-in flags say which methods the server offers."""
        return cls(
            id=user.id,
            email=user.email,
            phone_number=user.phone_number,
            display_name=user.display_name,
            is_active=user.is_active,
            is_superadmin=user.is_superuser,
            is_verified=user.email_verified or user.phone_verified,
            email_verified=user.email_verified,
            phone_verified=user.phone_verified,
            password_set=user.password_set,
            google_linked=user.google_linked,
            memberships=[
                MembershipView(
                    organization_id=organization.id, name=organization.name, role=role
                )
                for organization, role in memberships
            ],
            phone_sign_in_enabled=phone_sign_in_enabled,
            google_sign_in_enabled=google_sign_in_enabled,
        )


class SessionView(BaseModel):
    """An active sign-in session; `current` marks the one making the request."""

    id: str
    created_at: datetime
    last_used_at: datetime | None
    user_agent: str
    ip_address: str
    current: bool


@dataclass(frozen=True)
class AccountPolicy:
    """Account settings: the OTP secret, SMS regions, send and sign-in limits, enabled methods."""

    otp_secret: str
    allowed_sms_regions: frozenset[str] = frozenset({"VN"})
    send_cooldown_seconds: int = 60
    sends_per_destination_per_hour: int = 5
    sends_per_ip_per_hour: int = 20
    login_failures_per_window: int = 10
    login_window_seconds: int = 15 * 60
    # False when PHARMA_SMS__PROVIDER=none: phone codes are refused before any send.
    sms_enabled: bool = True
    # True when a Google OAuth client is configured; the settings page offers linking only then.
    google_enabled: bool = False


class AccountService:
    """Account use cases: codes, password reset, phone sign-in, profile and sessions."""

    def __init__(
        self,
        *,
        accounts: AccountRepository,
        codes: OneTimeCodeStore,
        limiter: RateLimiter,
        email: EmailSender,
        sms: SmsSender,
        hasher: PasswordHasher,
        sessions: SessionStore,
        clock: Clock,
        policy: AccountPolicy,
        memberships: MembershipLookup | None = None,
    ) -> None:
        """Wire the service; without `memberships` accounts list no organizations."""
        self._accounts = accounts
        self._codes = codes
        self._limiter = limiter
        self._slots = LimitSlots(limiter)
        self._email = email
        self._sms = sms
        self._hasher = hasher
        self._sessions = sessions
        self._clock = clock
        self._policy = policy
        self._memberships = memberships

    # Codes -------------------------------------------------------------------------

    def _send_limits(
        self, purpose: OtpPurpose, destination: str, client_ip: str | None
    ) -> list[Limit]:
        policy = self._policy
        limits = [
            Limit(
                f"otp-cooldown:{purpose.value}:{destination}",
                1,
                policy.send_cooldown_seconds,
            ),
            Limit(
                f"otp-send:{destination}", policy.sends_per_destination_per_hour, HOUR
            ),
        ]
        if client_ip is not None:
            limits.append(
                Limit(f"otp-send-ip:{client_ip}", policy.sends_per_ip_per_hour, HOUR)
            )
        return limits

    async def _limit_send(
        self, purpose: OtpPurpose, destination: str, client_ip: str | None
    ) -> None:
        """Take one send from every limit, or none of them and raise RateLimited.

        Runs before the account is looked up, so the answer never depends on whether the
        address has an account.
        """
        await self._slots.take_all(self._send_limits(purpose, destination, client_ip))

    async def _refund_send(self, purpose: OtpPurpose, destination: str) -> None:
        """Give the address its send back: a provider failure must not cost a resend.

        The IP keeps the count, so a failing provider cannot be hammered from one place.
        """
        await self._slots.release_all(self._send_limits(purpose, destination, None))

    async def _deliver_code(
        self,
        purpose: OtpPurpose,
        destination: str,
        user_id: uuid.UUID | None,
        locale: Locale,
    ) -> None:
        code = generate_code()
        now = self._clock.now()
        code_id = await self._codes.issue(
            purpose=purpose,
            destination=destination,
            user_id=user_id,
            digest=code_digest(self._policy.otp_secret, purpose, destination, code),
            expires_at=now + CODE_TTL,
            now=now,
        )
        try:
            if CHANNEL_BY_PURPOSE[purpose] is Channel.EMAIL:
                content = code_email(purpose, code, locale)
                await self._email.send(
                    to=destination,
                    subject=content.subject,
                    text=content.text,
                    html=content.html,
                )
            else:
                await self._sms.send(to=destination, text=code_sms(code, locale))
        except DeliveryError as exc:
            await self._codes.revoke(code_id, now)
            logger.warning("could not deliver a %s code: %s", purpose.value, exc)
            await self._refund_send(purpose, destination)
            raise DeliveryFailed("the code could not be delivered, try again") from exc

    async def _consume(
        self, purpose: OtpPurpose, destination: str, code: str
    ) -> OneTimeCode:
        now = self._clock.now()
        record = await self._codes.find_active(purpose, destination, now)
        if record is None:
            raise InvalidCode("the code is invalid or has expired")
        # Claim the guess first: counting only after a wrong answer lets parallel
        # guesses all pass the attempt check before any failure is recorded.
        if not await self._codes.claim_attempt(record.id):
            raise InvalidCode("the code is invalid or has expired")
        if not code_matches(self._policy.otp_secret, record, code):
            raise InvalidCode("the code is invalid or has expired")
        if not await self._codes.consume(record.id, now):
            raise InvalidCode("the code is invalid or has expired")
        return record

    def _phone(self, raw: str) -> str:
        try:
            number, region = normalize_phone(raw)
        except InvalidPhoneNumber as exc:
            raise PhoneNumberInvalid("the phone number is not valid") from exc
        if region not in self._policy.allowed_sms_regions:
            raise PhoneCountryNotAllowed("SMS cannot be sent to this country")
        return number

    @staticmethod
    def _check_password(password: str) -> None:
        problem = password_problem(password)
        if problem is not None:
            raise PasswordInvalid(problem)

    # Email verification ------------------------------------------------------------

    async def request_email_verification(
        self, email: str, *, locale: Locale, client_ip: str | None
    ) -> None:
        """Email a verification code when the address has an unverified account.

        Answers the same whether or not the account exists.

        Raises:
            RateLimited: If the address or the client IP sent too many codes.
            DeliveryFailed: If the email could not be sent.
        """
        address = normalize_email(email)
        await self._limit_send(OtpPurpose.VERIFY_EMAIL, address, client_ip)
        user = await self._accounts.get_by_email(address)
        if user is None or user.email_verified:
            return
        await self._deliver_code(OtpPurpose.VERIFY_EMAIL, address, user.id, locale)

    async def verify_email(
        self, email: str, code: str, password: str | None, *, client_ip: str | None
    ) -> uuid.UUID:
        """Prove the inbox and sign in, which also needs the account's password.

        A code alone would let the inbox owner sign in to an account someone else
        registered with their address, keeping that person's password. Without the
        password the way in is a password reset, which replaces it.
        """
        address = normalize_email(email)
        await self.check_login_allowed(address, client_ip)
        user = await self._accounts.get_by_email(address)
        if user is not None and user.password_set:
            hashed = await self._accounts.hashed_password(user.id)
            if (
                password is None
                or hashed is None
                or not await self._hasher.verify(password, hashed)
            ):
                await self.record_login_failure(address, client_ip)
                raise InvalidCredentials("the email or password is wrong")
        record = await self._consume(OtpPurpose.VERIFY_EMAIL, address, code)
        if user is None or user.id != record.user_id:
            raise InvalidCode("the code is invalid or has expired")
        if not user.is_active:
            raise AccountDisabled("this account is disabled")
        await self._accounts.mark_email_verified(user.id, self._clock.now())
        return user.id

    # Password reset ----------------------------------------------------------------

    async def request_password_reset(
        self, email: str, *, locale: Locale, client_ip: str | None
    ) -> None:
        """Email a password reset code when the address has an active account.

        Answers the same whether or not the account exists.

        Raises:
            RateLimited: If the address or the client IP sent too many codes.
            DeliveryFailed: If the email could not be sent.
        """
        address = normalize_email(email)
        await self._limit_send(OtpPurpose.RESET_PASSWORD, address, client_ip)
        user = await self._accounts.get_by_email(address)
        if user is None or not user.is_active:
            return
        await self._deliver_code(OtpPurpose.RESET_PASSWORD, address, user.id, locale)

    async def reset_password(self, email: str, code: str, new_password: str) -> None:
        """Set a new password with a reset code and sign out every session.

        Also marks the email verified, since the code reached its inbox.

        Raises:
            PasswordInvalid: If the new password is too weak.
            InvalidCode: If the code is wrong, expired or not for this account.
            AccountDisabled: If the account is disabled.
        """
        self._check_password(new_password)
        address = normalize_email(email)
        record = await self._consume(OtpPurpose.RESET_PASSWORD, address, code)
        user = await self._accounts.get_by_email(address)
        if user is None or user.id != record.user_id:
            raise InvalidCode("the code is invalid or has expired")
        if not user.is_active:
            raise AccountDisabled("this account is disabled")
        new_hash = await self._hasher.hash(new_password)
        # Sessions go first: if that fails the password is unchanged (the code is spent,
        # so the user asks for another), never a new password with old sessions alive.
        await self._sessions.delete_all(user.id)
        try:
            await self._accounts.set_password(user.id, new_hash)
            if not user.email_verified:
                # The code reached this inbox, which proves the address.
                await self._accounts.mark_email_verified(user.id, self._clock.now())
        finally:
            await self._sweep_sessions(user.id, keep=None)

    # Phone sign-in -----------------------------------------------------------------

    async def request_phone_login(
        self, phone: str, *, locale: Locale, client_ip: str | None
    ) -> None:
        """Text a sign-in code to a phone number, with or without an account.

        Raises:
            PhoneSignInDisabled: If SMS is turned off.
            PhoneNumberInvalid: If the number is not valid.
            PhoneCountryNotAllowed: If SMS cannot be sent to its country.
            RateLimited: If the number or the client IP sent too many codes.
            DeliveryFailed: If the SMS could not be sent.
        """
        self._require_sms()
        number = self._phone(phone)
        await self._limit_send(OtpPurpose.PHONE_LOGIN, number, client_ip)
        user = await self._accounts.get_by_phone(number)
        await self._deliver_code(
            OtpPurpose.PHONE_LOGIN, number, None if user is None else user.id, locale
        )

    async def login_with_phone(self, phone: str, code: str) -> uuid.UUID:
        """Sign in with a phone code, creating a phone-only account on first use.

        Returns:
            The id of the signed-in user.

        Raises:
            PhoneNumberInvalid: If the number is not valid.
            PhoneCountryNotAllowed: If its country is not allowed.
            InvalidCode: If the code is wrong or expired.
            AccountDisabled: If the account is disabled.
        """
        number = self._phone(phone)
        await self._consume(OtpPurpose.PHONE_LOGIN, number, code)
        user = await self._accounts.get_by_phone(number)
        if user is None:
            try:
                user = await self._accounts.create_phone_user(
                    phone=number,
                    hashed_password=await self._hasher.hash(secrets.token_urlsafe(32)),
                    now=self._clock.now(),
                )
            except AccountConflict:
                # Another request created it first; sign that account in.
                user = await self._accounts.get_by_phone(number)
                if user is None:
                    raise
        if not user.is_active:
            raise AccountDisabled("this account is disabled")
        return user.id

    # Password sign-in throttle (called by the fastapi-users UserManager) ----------

    def _login_keys(self, email: str, client_ip: str | None) -> list[str]:
        keys = [f"login:{normalize_email(email)}"]
        if client_ip is not None:
            keys.append(f"login-ip:{client_ip}")
        return keys

    async def check_login_allowed(self, email: str, client_ip: str | None) -> None:
        """Refuse a password sign-in while the email or IP has too many recent failures.

        Raises:
            RateLimited: If either limit is reached.
        """
        for key in self._login_keys(email, client_ip):
            retry_after = await self._limiter.check(
                key,
                limit=self._policy.login_failures_per_window,
                window_seconds=self._policy.login_window_seconds,
            )
            if retry_after is not None:
                raise RateLimited(retry_after)

    async def record_login_failure(self, email: str, client_ip: str | None) -> None:
        """Count a failed password sign-in against the email and the client IP."""
        for key in self._login_keys(email, client_ip):
            await self._limiter.hit(
                key,
                limit=self._policy.login_failures_per_window,
                window_seconds=self._policy.login_window_seconds,
            )

    # Profile and contact changes ----------------------------------------------------

    async def _require(self, user_id: uuid.UUID) -> AccountUser:
        user = await self._accounts.get(user_id)
        if user is None:
            raise AccountNotFound(str(user_id))
        return user

    async def get_account(self, user_id: uuid.UUID) -> AccountView:
        """Return the user's account with their organizations.

        Raises:
            AccountNotFound: If the user does not exist.
        """
        user = await self._require(user_id)
        memberships = (
            []
            if self._memberships is None
            else await self._memberships.list_for_user(user_id)
        )
        return AccountView.of(
            user,
            memberships=memberships,
            phone_sign_in_enabled=self._policy.sms_enabled,
            google_sign_in_enabled=self._policy.google_enabled,
        )

    def _require_sms(self) -> None:
        if not self._policy.sms_enabled:
            raise PhoneSignInDisabled("phone sign-in is turned off")

    async def update_profile(
        self, user_id: uuid.UUID, display_name: str
    ) -> AccountView:
        """Set the user's display name, trimmed.

        Raises:
            AccountNotFound: If the user does not exist.
        """
        await self._require(user_id)
        await self._accounts.update_display_name(user_id, display_name.strip())
        return await self.get_account(user_id)

    async def request_email_change(
        self, user_id: uuid.UUID, email: str, *, locale: Locale, client_ip: str | None
    ) -> None:
        """Email a code that confirms a new sign-in email.

        Raises:
            AccountNotFound: If the user does not exist.
            RateLimited: If the address or the client IP sent too many codes.
            EmailAlreadyUsed: If another account has the address.
            InvalidInput: If it is already the user's verified email.
            DeliveryFailed: If the email could not be sent.
        """
        user = await self._require(user_id)
        address = normalize_email(email)
        # Limit first: the 409 below tells a signed-in user which addresses have accounts.
        await self._limit_send(OtpPurpose.CHANGE_EMAIL, address, client_ip)
        owner = await self._accounts.get_by_email(address)
        if owner is not None and owner.id != user_id:
            raise EmailAlreadyUsed("this email belongs to another account")
        if user.email == address and user.email_verified:
            raise InvalidInput("this is already your email")
        await self._deliver_code(OtpPurpose.CHANGE_EMAIL, address, user_id, locale)

    async def confirm_email_change(
        self, user_id: uuid.UUID, email: str, code: str, *, locale: Locale
    ) -> AccountView:
        """Switch to the new email with its code and notify the previous address.

        A failed notice is logged, not raised.

        Raises:
            EmailAlreadyUsed: If another account has the address.
            InvalidCode: If the code is wrong, expired or not the user's.
            AccountNotFound: If the user does not exist.
        """
        address = normalize_email(email)
        # Check before the code is used: a refusal here must leave it for a retry.
        owner = await self._accounts.get_by_email(address)
        if owner is not None and owner.id != user_id:
            raise EmailAlreadyUsed("this email belongs to another account")
        record = await self._consume(OtpPurpose.CHANGE_EMAIL, address, code)
        if record.user_id != user_id:
            raise InvalidCode("the code is invalid or has expired")
        user = await self._require(user_id)
        try:
            await self._accounts.set_email(user_id, address, self._clock.now())
        except AccountConflict as exc:
            raise EmailAlreadyUsed("this email belongs to another account") from exc
        if user.email is not None and user.email != address:
            notice = email_changed_notice(address, locale)
            try:
                await self._email.send(
                    to=user.email,
                    subject=notice.subject,
                    text=notice.text,
                    html=notice.html,
                )
            except DeliveryError as exc:
                logger.warning("could not notify the previous email: %s", exc)
        return await self.get_account(user_id)

    async def request_phone_change(
        self, user_id: uuid.UUID, phone: str, *, locale: Locale, client_ip: str | None
    ) -> None:
        """Text a code that confirms a new phone number.

        Raises:
            AccountNotFound: If the user does not exist.
            PhoneSignInDisabled: If SMS is turned off.
            PhoneNumberInvalid: If the number is not valid.
            PhoneCountryNotAllowed: If SMS cannot be sent to its country.
            RateLimited: If the number or the client IP sent too many codes.
            PhoneAlreadyUsed: If another account has the number.
            DeliveryFailed: If the SMS could not be sent.
        """
        await self._require(user_id)
        self._require_sms()
        number = self._phone(phone)
        await self._limit_send(OtpPurpose.CHANGE_PHONE, number, client_ip)
        owner = await self._accounts.get_by_phone(number)
        if owner is not None and owner.id != user_id:
            raise PhoneAlreadyUsed("this phone number belongs to another account")
        await self._deliver_code(OtpPurpose.CHANGE_PHONE, number, user_id, locale)

    async def confirm_phone_change(
        self, user_id: uuid.UUID, phone: str, code: str
    ) -> AccountView:
        """Switch to the new phone number with its code.

        Raises:
            PhoneNumberInvalid: If the number is not valid.
            PhoneCountryNotAllowed: If its country is not allowed.
            PhoneAlreadyUsed: If another account has the number.
            InvalidCode: If the code is wrong, expired or not the user's.
        """
        number = self._phone(phone)
        owner = await self._accounts.get_by_phone(number)
        if owner is not None and owner.id != user_id:
            raise PhoneAlreadyUsed("this phone number belongs to another account")
        record = await self._consume(OtpPurpose.CHANGE_PHONE, number, code)
        if record.user_id != user_id:
            raise InvalidCode("the code is invalid or has expired")
        try:
            await self._accounts.set_phone(user_id, number, self._clock.now())
        except AccountConflict as exc:
            raise PhoneAlreadyUsed(
                "this phone number belongs to another account"
            ) from exc
        return await self.get_account(user_id)

    async def change_password(
        self,
        user_id: uuid.UUID,
        *,
        current_password: str | None,
        new_password: str,
        current_token: str | None,
        client_ip: str | None = None,
    ) -> None:
        """Set a new password and sign out every other session.

        The current password is required when a password is set; wrong guesses count
        against the sign-in limits of the account's email (or phone) and the client IP.

        Raises:
            PasswordInvalid: If the new password is too weak.
            AccountNotFound: If the user does not exist.
            CurrentPasswordInvalid: If the current password is missing or wrong.
            RateLimited: If there were too many recent wrong passwords.
        """
        self._check_password(new_password)
        user = await self._require(user_id)
        if user.password_set:
            identifier = user.email or user.phone_number or str(user_id)
            await self.check_login_allowed(identifier, client_ip)
            hashed = await self._accounts.hashed_password(user_id)
            if (
                current_password is None
                or hashed is None
                or not await self._hasher.verify(current_password, hashed)
            ):
                await self.record_login_failure(identifier, client_ip)
                raise CurrentPasswordInvalid("the current password is wrong")
        new_hash = await self._hasher.hash(new_password)
        # Sign the others out first: if this fails the password is unchanged, and if
        # `set_password` fails afterwards the old password has no other live session.
        # The current session is kept, so the user is never locked out.
        await self._sessions.delete_all(user_id, keep=current_token)
        await self._accounts.set_password(user_id, new_hash)
        await self._sweep_sessions(user_id, keep=current_token)

    async def _sweep_sessions(self, user_id: uuid.UUID, *, keep: str | None) -> None:
        """Sign out sessions created while the password was changing, best effort.

        A sign-in that checked the old password may store its session after the first
        revocation. The password is already changed, so a failure here is only logged.
        """
        try:
            await self._sessions.delete_all(user_id, keep=keep)
        except Exception:
            logger.exception("could not sweep sessions after a password change")

    async def unlink_google(self, user_id: uuid.UUID) -> AccountView:
        """Unlink the user's Google sign-in, if linked.

        Raises:
            AccountNotFound: If the user does not exist.
            LastSignInMethod: If Google is the only way left to sign in.
        """
        user = await self._require(user_id)
        if user.google_linked:
            if not user.sign_in_methods() - {SignInMethod.GOOGLE}:
                raise LastSignInMethod(
                    "add another way to sign in before removing Google"
                )
            await self._accounts.unlink_oauth(user_id, SignInMethod.GOOGLE.value)
        return await self.get_account(user_id)

    # Sessions -------------------------------------------------------------------------

    async def list_sessions(
        self, user_id: uuid.UUID, current_token: str | None
    ) -> list[SessionView]:
        """List the user's unexpired sessions, newest first, marking the one of `current_token`."""
        return [
            SessionView(
                id=session_id_of(record.token),
                created_at=record.created_at,
                last_used_at=record.last_used_at,
                user_agent=record.user_agent,
                ip_address=record.ip_address,
                current=current_token is not None
                and hmac.compare_digest(record.token, current_token),
            )
            for record in await self._sessions.for_user(user_id)
        ]

    async def revoke_session(self, user_id: uuid.UUID, session_id: str) -> None:
        """Sign out one of the user's sessions by its public id.

        Raises:
            SessionNotFound: If the user has no such session.
        """
        for record in await self._sessions.for_user(user_id):
            if hmac.compare_digest(session_id_of(record.token), session_id):
                await self._sessions.delete(user_id, record.token)
                return
        raise SessionNotFound(session_id)

    async def revoke_other_sessions(
        self, user_id: uuid.UUID, current_token: str | None
    ) -> int:
        """Sign out every session of the user but the current one; return how many ended."""
        return await self._sessions.delete_all(user_id, keep=current_token)
