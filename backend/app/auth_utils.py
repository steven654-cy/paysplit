from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
import smtplib
from email.message import EmailMessage


def generate_verification_token() -> str:
    return secrets.token_urlsafe(32)


def generate_reset_token() -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)
    return token, expires_at


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_digest = stored_hash.split("$", 1)
    except ValueError:
        return False
    actual_digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(actual_digest, expected_digest)


def send_verification_email(to_email: str, full_name: str, verify_url: str) -> dict:
    smtp_host = os.getenv("SMTP_HOST", "smtp.zeptomail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "465"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("FROM_EMAIL", "noreply@talentnation.ai")

    if not smtp_user or not smtp_pass:
        return {
            "sent": False,
            "mode": "dev_fallback",
            "verify_url": verify_url,
        }

    msg = EmailMessage()
    msg["Subject"] = "Verify your PaySplit account"
    msg["From"] = f"PaySplit <{from_email}>"
    msg["To"] = to_email

    first_name = full_name.split()[0] if full_name else "there"
    msg.set_content(
        f"Hi {first_name},\n\n"
        f"Welcome to PaySplit! Click the link below to verify your email address and activate your account:\n\n"
        f"{verify_url}\n\n"
        f"If you did not create this account, you can safely ignore this email."
    )

    try:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return {"sent": True, "mode": "zeptomail_smtp"}
    except Exception as exc:
        return {
            "sent": False,
            "mode": "smtp_error_fallback",
            "error": str(exc),
            "verify_url": verify_url,
        }


def send_password_reset_email(to_email: str, full_name: str, reset_url: str) -> dict:
    smtp_host = os.getenv("SMTP_HOST", "smtp.zeptomail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "465"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("FROM_EMAIL", "noreply@talentnation.ai")

    if not smtp_user or not smtp_pass:
        return {
            "sent": False,
            "mode": "dev_fallback",
            "reset_url": reset_url,
        }

    msg = EmailMessage()
    msg["Subject"] = "Reset your PaySplit password"
    msg["From"] = f"PaySplit <{from_email}>"
    msg["To"] = to_email

    first_name = full_name.split()[0] if full_name else "there"
    msg.set_content(
        f"Hi {first_name},\n\n"
        f"We received a request to reset your PaySplit password. Click the link below to set a new password (valid for 30 minutes):\n\n"
        f"{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )

    try:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return {"sent": True, "mode": "zeptomail_smtp"}
    except Exception as exc:
        return {
            "sent": False,
            "mode": "smtp_error_fallback",
            "error": str(exc),
            "reset_url": reset_url,
        }