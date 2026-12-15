import os
import httpx
from dotenv import load_dotenv

load_dotenv()

DIDIT_API_KEY = os.getenv("DIDIT_API_KEY")
DIDIT_WORKFLOW_ID = os.getenv("DIDIT_WORKFLOW_ID")
DIDIT_BASE_URL = "https://verification.didit.me/v3"


def create_kyc_session(user_id: str, email: str, callback_url: str | None = None) -> dict:
    """
    Provider-agnostic interface for starting a KYC verification session.
    Returns: {"provider": "didit", "session_id": str, "verification_url": str, "status": str}
    """
    if not DIDIT_API_KEY or not DIDIT_WORKFLOW_ID:
        raise RuntimeError("DIDIT_API_KEY or DIDIT_WORKFLOW_ID is missing in backend/.env")

    payload = {
        "workflow_id": DIDIT_WORKFLOW_ID,
        "vendor_data": user_id,
        "contact_details": {
            "email": email,
            "send_notification_emails": False,
        },
    }
    if callback_url:
        payload["callback"] = callback_url

    headers = {
        "x-api-key": DIDIT_API_KEY,
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=15.0) as client:
        response = client.post(f"{DIDIT_BASE_URL}/session/", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    return {
        "provider": "didit",
        "session_id": data["session_id"],
        "verification_url": data["url"],
        "status": data.get("status", "Not Started"),
    }


def fetch_kyc_decision(session_id: str) -> dict:
    """Fetches the latest verification status/decision from Didit."""
    if not DIDIT_API_KEY:
        raise RuntimeError("DIDIT_API_KEY is missing in backend/.env")

    headers = {"x-api-key": DIDIT_API_KEY}

    with httpx.Client(timeout=15.0) as client:
        response = client.get(f"{DIDIT_BASE_URL}/session/{session_id}/decision/", headers=headers)
        response.raise_for_status()
        data = response.json()

    return {
        "session_id": session_id,
        "raw_status": data.get("status", "Not Started"),
    }