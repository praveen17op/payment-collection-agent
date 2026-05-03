"""
Input validators for payment agent.
All validation runs Python-side before any API call.
"""

import re
from datetime import datetime
from typing import Optional, Tuple


# ── Card Number ───────────────────────────────────────────────────────────────

def luhn_check(number: str) -> bool:
    """Standard Luhn algorithm."""
    digits = [int(d) for d in number if d.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    total = 0
    for i, digit in enumerate(reversed(digits)):
        if i % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def validate_card_number(card_number: str) -> bool:
    """Validates card number: digits only, correct length, passes Luhn."""
    number = re.sub(r"\s+", "", card_number)
    if not number.isdigit():
        return False
    if len(number) not in range(13, 20):
        return False
    return luhn_check(number)


def is_amex(card_number: str) -> bool:
    """Amex cards start with 34 or 37."""
    number = re.sub(r"\s+", "", card_number)
    return number.startswith("34") or number.startswith("37")


# ── CVV ───────────────────────────────────────────────────────────────────────

def validate_cvv(cvv: str, card_number: str = "") -> bool:
    """
    3 digits for standard cards, 4 for Amex.
    """
    cvv = str(cvv).strip()
    if not cvv.isdigit():
        return False
    expected_length = 4 if is_amex(card_number) else 3
    return len(cvv) == expected_length


# ── Expiry ────────────────────────────────────────────────────────────────────

def validate_expiry(
    month: Optional[int],
    year: Optional[int]
) -> Tuple[bool, str]:
    """
    Validates expiry month/year.
    Returns (is_valid, error_message).
    """
    try:
        month = int(month)
        year = int(year)
    except (TypeError, ValueError):
        return False, "Expiry month and year must be numbers."

    if month < 1 or month > 12:
        return False, "Expiry month must be between 1 and 12."

    if year < 100:
        # Handle 2-digit year gracefully
        year += 2000

    now = datetime.now()
    # Card is valid through end of expiry month
    if year < now.year or (year == now.year and month < now.month):
        return False, "This card has expired. Please use a different card."

    return True, ""


# ── Amount ────────────────────────────────────────────────────────────────────

def validate_amount(
    amount,
    balance: Optional[float] = None
) -> Tuple[bool, str]:
    """
    Amount must be > 0, ≤ balance, and have at most 2 decimal places.
    """
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Please enter a valid payment amount."

    if amount <= 0:
        return False, "Payment amount must be greater than zero."

    # Check decimal places
    amount_str = f"{amount:.10f}".rstrip("0")
    if "." in amount_str:
        decimals = len(amount_str.split(".")[1])
        if decimals > 2:
            return False, "Amount can have at most 2 decimal places."

    if balance is not None and amount > balance:
        return False, f"Amount exceeds your outstanding balance of ₹{balance:,.2f}."

    return True, ""


# ── Date of Birth ─────────────────────────────────────────────────────────────

def validate_dob(dob_str: str) -> Tuple[bool, str]:
    """
    Validates DOB in YYYY-MM-DD format.
    Handles leap year edge cases (e.g., 1988-02-29 is valid).
    """
    try:
        parsed = datetime.strptime(dob_str.strip(), "%Y-%m-%d")
        # Must be in the past
        if parsed.date() >= datetime.now().date():
            return False, "Date of birth must be in the past."
        return True, ""
    except ValueError:
        return False, "Please provide date of birth in YYYY-MM-DD format."


# ── Aadhaar Last 4 ────────────────────────────────────────────────────────────

def validate_aadhaar_last4(value: str) -> bool:
    """Must be exactly 4 digits."""
    return bool(re.fullmatch(r"\d{4}", str(value).strip()))


# ── Pincode ───────────────────────────────────────────────────────────────────

def validate_pincode(value: str) -> bool:
    """Indian pincode: 6 digits."""
    return bool(re.fullmatch(r"\d{6}", str(value).strip()))
