"""
Run this FIRST before testing the agent.
It checks the API directly so you can see exactly what's coming back.

Usage: python debug.py
"""

import requests
import json

BASE_URL = "https://se-payment-verification-api.service.external.usea2.aws.prodigaltech.com/openapi"

print("=" * 60)
print("  API Debug Check")
print("=" * 60)

# ── Test 1: Raw HTTP ──────────────────────────────────────────
print("\n[1] Testing raw HTTP to lookup-account...")
try:
    resp = requests.post(
        f"{BASE_URL}/api/lookup-account",
        json={"account_id": "ACC1001"},
        timeout=10
    )
    print(f"    Status code : {resp.status_code}")
    print(f"    Content-Type: {resp.headers.get('Content-Type', 'not set')}")
    print(f"    Raw body    : {repr(resp.text[:300])}")

    try:
        parsed = resp.json()
        print(f"    Parsed JSON : {json.dumps(parsed, indent=2)}")
    except Exception as e:
        print(f"    JSON parse failed: {e}")

except requests.exceptions.ConnectionError as e:
    print(f"    CONNECTION ERROR: {e}")
except requests.exceptions.Timeout:
    print("    TIMEOUT: Server did not respond in 10s")
except Exception as e:
    print(f"    UNEXPECTED ERROR: {e}")

# ── Test 2: Via tools.py ──────────────────────────────────────
print("\n[2] Testing via tools.lookup_account()...")
try:
    from tools import lookup_account
    result = lookup_account("ACC1001")
    print(f"    Result: {json.dumps(result, indent=2)}")

    if "error_code" in result:
        print(f"\n    ⚠️  Error code: {result['error_code']}")
        print(f"    Message: {result.get('message', 'none')}")
    else:
        print(f"\n    ✅ Account found: {result.get('full_name')}, balance: {result.get('balance')}")

except Exception as e:
    print(f"    EXCEPTION: {type(e).__name__}: {e}")

# ── Test 3: Bad account ID ────────────────────────────────────
print("\n[3] Testing with invalid account ID (ACCBAD)...")
try:
    from tools import lookup_account
    result = lookup_account("ACCBAD")
    print(f"    Result: {json.dumps(result, indent=2)}")
except Exception as e:
    print(f"    EXCEPTION: {type(e).__name__}: {e}")

print("\n" + "=" * 60)
print("  Paste the output above when reporting issues.")
print("=" * 60)
