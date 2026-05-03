"""
API tool wrappers for the payment agent.
All HTTP calls to the external payment/verification API live here.
"""

import requests

BASE_URL = "https://se-payment-verification-api.service.external.usea2.aws.prodigaltech.com"


def _safe_json(resp: requests.Response, fallback_error: str) -> dict:
    """
    Safely parse a response as JSON.
    If the body is not valid JSON (e.g. plain-text error from a proxy or server),
    return a structured error dict instead of raising.
    """
    try:
        return resp.json()
    except Exception:
        return {
            "error_code": "api_error",
            "http_status": resp.status_code,
            "message": f"{fallback_error} (HTTP {resp.status_code}: {resp.text[:200]})"
        }


def lookup_account(account_id: str) -> dict:
    """
    POST /api/lookup-account
    Returns account details on 200, or a structured error dict on any failure.
    """
    try:
        resp = requests.post(
            f"{BASE_URL}/api/lookup-account",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            json={"account_id": account_id},
            timeout=10
        )

        data = _safe_json(resp, "Account lookup failed")

        # Treat any non-2xx that didn't already return an error_code
        if not resp.ok and "error_code" not in data:
            data["error_code"] = "api_error"

        return data

    except requests.exceptions.Timeout:
        return {"error_code": "timeout", "message": "Account lookup timed out. Please try again."}
    except requests.exceptions.ConnectionError:
        return {"error_code": "connection_error", "message": "Could not reach the account server. Please try again."}
    except requests.exceptions.RequestException as e:
        return {"error_code": "network_error", "message": f"Network error: {str(e)}"}


def process_payment(
    account_id: str,
    amount: float,
    cardholder_name: str,
    card_number: str,
    cvv: str,
    expiry_month: int,
    expiry_year: int
) -> dict:
    """
    POST /api/process-payment
    Returns success with transaction_id, or a structured failure dict.
    """
    payload = {
        "account_id": account_id,
        "amount": round(float(amount), 2),
        "payment_method": {
            "type": "card",
            "card": {
                "cardholder_name": cardholder_name,
                "card_number": card_number.replace(" ", ""),
                "cvv": str(cvv),
                "expiry_month": int(expiry_month),
                "expiry_year": int(expiry_year)
            }
        }
    }
    try:
        resp = requests.post(
            f"{BASE_URL}/api/process-payment",
            json=payload,
            timeout=10
        )

        data = _safe_json(resp, "Payment request failed")

        if not resp.ok and "error_code" not in data:
            data["error_code"] = "api_error"
            data.setdefault("success", False)

        return data

    except requests.exceptions.Timeout:
        return {"success": False, "error_code": "timeout", "message": "Payment timed out. Please try again."}
    except requests.exceptions.ConnectionError:
        return {"success": False, "error_code": "connection_error", "message": "Could not reach the payment server. Please try again."}
    except requests.exceptions.RequestException as e:
        return {"success": False, "error_code": "network_error", "message": f"Network error: {str(e)}"}
