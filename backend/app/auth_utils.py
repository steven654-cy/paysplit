import hashlib
import os
import secrets
import httpx


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, expected_digest = stored_hash.split("$", 1)
    actual_digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return secrets.compare_digest(actual_digest, expected_digest)


def generate_verification_token() -> str:
    return secrets.token_urlsafe(32)


async def send_verification_email(email: str, full_name: str, verify_url: str) -> dict:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    from_email = os.getenv("FROM_EMAIL", "PaySplit <onboarding@resend.dev>").strip()

    if not api_key:
        return {"sent": False, "mode": "dev_fallback", "verify_url": verify_url}

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": from_email,
                "to": [email],
                "subject": "Verify your PaySplit account",
                "html": (
                    f"<p>Hi {full_name},</p>"
                    f"<p>Welcome to PaySplit. Click the link below to verify your email address:</p>"
                    f'<p><a href="{verify_url}">Verify My Email</a></p>'
                ),
            },
        )
        resp.raise_for_status()
        return {"sent": True, "mode": "resend", "verify_url": verify_url}