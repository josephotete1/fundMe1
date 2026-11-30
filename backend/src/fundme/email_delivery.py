"""Transactional verification email; credentials and codes never enter logs."""

import smtplib
import ssl
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import make_msgid

import httpx
from email_validator import EmailNotValidError, validate_email

from fundme.config import Settings
from fundme.domain import DomainError


# Normalize the mailbox identifier so registration and sign-in find the same account.
def normalize_email(value: str) -> str:
    try:
        address = validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False)
        return address.ascii_email.lower()
    except (EmailNotValidError, ValueError):
        raise DomainError("invalid_email", "Enter a valid email address.") from None


@contextmanager
def authenticated_smtp(host: str, port: int, username: str, password: str):
    """Verify the server's TLS certificate before sending mailbox credentials."""
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=12, context=context)
    elif port == 587:
        server = smtplib.SMTP(host, port, timeout=12)
    else:
        raise ValueError("Use SMTP port 465 or 587.")
    # Port 587 begins with a plain connection. Upgrade it to TLS before submitting credentials.
    with server:
        if port == 587:
            server.starttls(context=context)
        server.login(username, password)
        yield server


def send_verification(
    settings: Settings, email: str, code: str, challenge: str, locale: str
) -> None:
    """Send the localized code. Delivery errors tell the caller to invalidate the challenge."""
    if locale == "fr-NG":
        subject = "Votre code de vérification fundMe"
        message = (
            f"Votre code de vérification fundMe est : {code}\n\n"
            "Il expire dans 5 minutes. Ne partagez pas ce code.\n"
            "Si vous n’avez pas demandé ce code, ignorez ce message."
        )
    else:
        subject = "Your fundMe verification code"
        message = (
            f"Your fundMe verification code is: {code}\n\n"
            "It expires in 5 minutes. Do not share this code.\n"
            "If you did not request this code, you can ignore this email."
        )
    if settings.email_provider == "smtp":
        mail = EmailMessage()
        mail["Subject"], mail["From"], mail["To"] = subject, settings.email_from, email
        mail["Message-ID"] = make_msgid()
        mail.set_content(message)
        try:
            with authenticated_smtp(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_username,
                settings.smtp_password,
            ) as server:
                if server.send_message(mail):
                    raise ValueError("Email not accepted")
        except OSError:
            # SMTP errors can contain addresses and provider response text.
            raise ValueError("Email not accepted") from None
        return
    # Resend uses the challenge ID to recognize another attempt to deliver the same message.
    response = httpx.post(
        "https://api.resend.com/emails",
        headers={
            "Authorization": f"Bearer {settings.resend_api_key}",
            "Idempotency-Key": f"fundme-verification-{challenge}",
        },
        json={"from": settings.email_from, "to": [email], "subject": subject, "text": message},
        timeout=12,
    )
    response.raise_for_status()
    accepted = response.json()
    if (
        not isinstance(accepted, dict)
        or not isinstance(accepted.get("id"), str)
        or not accepted["id"].strip()
    ):
        raise ValueError("Email not accepted")
