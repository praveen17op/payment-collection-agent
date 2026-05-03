"""
Payment Collection AI Agent — Gemini Edition
Uses Google Gemini as the LLM backbone with strict Python-side state guards.
"""

import json
import os
from enum import Enum
from typing import Optional

import google.genai as genai
import google.genai.types as types

from tools import lookup_account, process_payment
from validators import validate_card_number, validate_cvv, validate_expiry, validate_amount


# ── Stage Enum ────────────────────────────────────────────────────────────────

class Stage(str, Enum):
    GREETING           = "greeting"
    COLLECT_ACCOUNT_ID = "collect_account_id"
    COLLECT_IDENTITY   = "collect_identity"
    SHOW_BALANCE       = "show_balance"
    COLLECT_PAYMENT    = "collect_payment"
    DONE               = "done"
    LOCKED             = "locked"


MAX_VERIFY_ATTEMPTS = 3
GEMINI_MODEL        = "gemini-3-flash-preview"


# ── Tool Declarations ─────────────────────────────────────────────────────────

TOOL_DECLARATIONS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="lookup_account",
            description=(
                "Look up a customer account by account ID. "
                "Call this as soon as you have a valid-looking account ID from the user. "
                "NEVER share the returned dob, aadhaar_last4, or pincode with the user."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "account_id": types.Schema(
                        type=types.Type.STRING,
                        description="The account ID, e.g. ACC1001"
                    )
                },
                required=["account_id"]
            )
        ),
        types.FunctionDeclaration(
            name="verify_identity",
            description=(
                "Verify the user's identity. Call this once you have the user's full name "
                "AND at least one secondary factor: dob (YYYY-MM-DD), aadhaar_last4 (4 digits), "
                "or pincode (6 digits). Do NOT call before lookup_account succeeds."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "full_name":     types.Schema(type=types.Type.STRING, description="Exactly as provided by the user"),
                    "dob":           types.Schema(type=types.Type.STRING, description="YYYY-MM-DD, if provided"),
                    "aadhaar_last4": types.Schema(type=types.Type.STRING, description="4 digits, if provided"),
                    "pincode":       types.Schema(type=types.Type.STRING, description="6 digits, if provided"),
                },
                required=["full_name"]
            )
        ),
        types.FunctionDeclaration(
            name="process_payment",
            description=(
                "Process a card payment. Only call after verify_identity returns success=true. "
                "Validate all fields before calling."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "amount":          types.Schema(type=types.Type.NUMBER,  description="Payment amount > 0 and <= balance"),
                    "cardholder_name": types.Schema(type=types.Type.STRING),
                    "card_number":     types.Schema(type=types.Type.STRING,  description="16 digits, no spaces"),
                    "cvv":             types.Schema(type=types.Type.STRING,  description="3 or 4 digits"),
                    "expiry_month":    types.Schema(type=types.Type.INTEGER, description="1-12"),
                    "expiry_year":     types.Schema(type=types.Type.INTEGER, description="4-digit year"),
                },
                required=["amount", "cardholder_name", "card_number", "cvv", "expiry_month", "expiry_year"]
            )
        ),
    ]
)


# ── System Prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a professional, friendly payment collection agent for a financial services company.
Guide users through the payment flow step by step. Be concise and warm.

## Conversation Flow (strict order)
1. Greet and ask for Account ID
2. Call lookup_account once you have it
3. Collect identity: ask for full name, then at least one of — DOB (YYYY-MM-DD), Aadhaar last 4, or pincode
4. Call verify_identity with collected data
5. On success: share the outstanding balance, ask payment amount
6. Collect card details: card number, cardholder name, expiry (month + year), CVV
7. Call process_payment
8. Confirm outcome and close

## Verification Rules
- Name matching is STRICT and case-sensitive
- You need full name + at least one secondary factor before calling verify_identity
- NEVER tell the user what the correct DOB / Aadhaar / pincode is
- If verification fails, say which field was wrong but not the correct value
- After {max_attempts} failed attempts the session is locked — tell the user to contact support

## Payment Rules
- Partial payments (amount < balance) are allowed
- Do NOT skip verification even if the user offers card details early
- Map API errors to friendly messages:
  insufficient_balance -> "Amount exceeds your outstanding balance"
  invalid_card -> "Card number is invalid — please re-enter"
  invalid_cvv -> "CVV is incorrect — please re-enter"
  invalid_expiry -> "Card is expired or expiry is invalid"
  invalid_amount -> "Payment amount is invalid"

## Tool Result Interpretation
- If lookup_account returns status=found: proceed to identity collection
- If lookup_account returns status=not_found: tell user the account ID was not found, ask to re-check
- If lookup_account returns status=error: tell user there was a SERVER/NETWORK issue (NOT that account wasn't found), ask them to try again
- Always follow the agent_instruction field in tool results when present

## Current State
{state_summary}
"""


# ── Agent ─────────────────────────────────────────────────────────────────────

class Agent:
    def __init__(self, debug: bool = False):
        self.client = genai.Client()   # reads GEMINI_API_KEY from env
        self.debug  = debug or os.environ.get("AGENT_DEBUG") == "1"

        # Conversation history as Gemini Content objects
        self.history: list[types.Content] = []

        # State
        self.stage         = Stage.GREETING
        self.account_id:   Optional[str]  = None
        self.account_data: Optional[dict] = None
        self.verified      = False
        self.verify_attempts = 0
        self.payment_done  = False

    # ── Public Interface ──────────────────────────────────────────────────────

    def next(self, user_input: str) -> dict:
        if self.stage in (Stage.DONE, Stage.LOCKED):
            return {"message": "This session has ended. Please start a new conversation."}

        self.history.append(
            types.Content(role="user", parts=[types.Part(text=user_input)])
        )

        reply = self._run_loop()

        self.history.append(
            types.Content(role="model", parts=[types.Part(text=reply)])
        )

        return {"message": reply}

    # ── Agentic Loop ──────────────────────────────────────────────────────────

    def _run_loop(self) -> str:
        working_history = list(self.history)

        while True:
            response = self.client.models.generate_content(
                model=GEMINI_MODEL,
                config=types.GenerateContentConfig(
                    system_instruction=self._system_prompt(),
                    tools=[TOOL_DECLARATIONS],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        disable=True
                    ),
                    temperature=0.2,
                ),
                contents=working_history,
            )

            candidate = response.candidates[0]
            parts      = candidate.content.parts

            function_calls = [p for p in parts if p.function_call is not None]
            text_parts     = [p.text for p in parts if p.text is not None]

            if self.debug:
                print(f"\n[DEBUG] Gemini response — text: {text_parts}, tool_calls: {[p.function_call.name for p in function_calls]}")

            if not function_calls:
                return " ".join(t for t in text_parts if t).strip()

            # Append model turn (with function calls) to working history
            working_history.append(candidate.content)

            # Execute each function call
            function_response_parts = []
            for part in parts:
                if part.function_call is None:
                    continue
                fc     = part.function_call
                args   = dict(fc.args)
                result = self._dispatch(fc.name, args)

                if self.debug:
                    print(f"[DEBUG] Tool '{fc.name}' args={args} → result={result}")

                function_response_parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            name=fc.name,
                            response=result
                        )
                    )
                )

            working_history.append(
                types.Content(role="user", parts=function_response_parts)
            )

    # ── Tool Dispatch ─────────────────────────────────────────────────────────

    def _dispatch(self, name: str, inputs: dict) -> dict:
        if name == "lookup_account":
            return self._tool_lookup(inputs)
        if name == "verify_identity":
            return self._tool_verify(inputs)
        if name == "process_payment":
            return self._tool_payment(inputs)
        return {"error": f"Unknown tool: {name}"}

    def _tool_lookup(self, inputs: dict) -> dict:
        account_id = inputs.get("account_id", "").strip()
        result     = lookup_account(account_id)

        if "error_code" in result:
            error_code = result["error_code"]

            if error_code == "account_not_found":
                # Genuine "no such account" — tell user to re-check their ID
                return {
                    "status": "not_found",
                    "error_code": "account_not_found",
                    "agent_instruction": (
                        "No account exists with that ID. "
                        "Tell the user the account ID was not found and ask them to double-check it."
                    )
                }
            else:
                # Network / server / parsing error — NOT a missing account
                # Critically: do NOT say "account not found" for these
                return {
                    "status": "error",
                    "error_code": error_code,
                    "agent_instruction": (
                        "There was a temporary server or network issue — this does NOT mean the account ID is wrong. "
                        "Apologise for the inconvenience and ask the user to try again in a moment."
                    ),
                    "technical_detail": result.get("message", "")
                }

        # Success — store privately, return safe subset to Gemini
        self.account_data = result
        self.account_id   = account_id
        self.stage        = Stage.COLLECT_IDENTITY

        return {
            "status":     "found",
            "account_id": result["account_id"],
            "balance":    result["balance"],
            # Gemini uses this for verification but must NEVER share it with the user
            "_private_verification": {
                "full_name":     result["full_name"],
                "dob":           result["dob"],
                "aadhaar_last4": result["aadhaar_last4"],
                "pincode":       result["pincode"],
            }
        }

    def _tool_verify(self, inputs: dict) -> dict:
        if not self.account_data:
            return {"success": False, "reason": "Account not loaded. Call lookup_account first."}
        if self.stage == Stage.LOCKED:
            return {"success": False, "reason": "Session locked."}

        ref           = self.account_data
        provided_name = inputs.get("full_name", "").strip()

        name_ok      = (provided_name == ref["full_name"])
        secondary_ok = False
        factor_used  = None

        if inputs.get("dob") and inputs["dob"].strip() == ref["dob"]:
            secondary_ok = True
            factor_used  = "dob"
        if not secondary_ok and inputs.get("aadhaar_last4") and \
                str(inputs["aadhaar_last4"]).strip() == str(ref["aadhaar_last4"]):
            secondary_ok = True
            factor_used  = "aadhaar_last4"
        if not secondary_ok and inputs.get("pincode") and \
                str(inputs["pincode"]).strip() == str(ref["pincode"]):
            secondary_ok = True
            factor_used  = "pincode"

        if name_ok and secondary_ok:
            self.verified = True
            self.stage    = Stage.SHOW_BALANCE
            return {"success": True, "balance": ref["balance"], "factor_used": factor_used}

        self.verify_attempts += 1
        remaining = MAX_VERIFY_ATTEMPTS - self.verify_attempts

        if self.verify_attempts >= MAX_VERIFY_ATTEMPTS:
            self.stage = Stage.LOCKED
            return {
                "success": False,
                "reason":  "max_attempts_exceeded",
                "message": "Verification failed 3 times. Session is now locked."
            }

        wrong_field = "full_name" if not name_ok else "secondary_factor"
        return {
            "success":            False,
            "wrong_field":        wrong_field,
            "attempts_remaining": remaining,
            "message":            f"Verification failed. {remaining} attempt(s) remaining."
        }

    def _tool_payment(self, inputs: dict) -> dict:
        if not self.verified:
            return {"success": False, "error_code": "not_verified",
                    "message": "User not verified — cannot process payment."}

        card_number = str(inputs.get("card_number", "")).replace(" ", "")
        cvv         = str(inputs.get("cvv", ""))
        exp_month   = inputs.get("expiry_month")
        exp_year    = inputs.get("expiry_year")
        amount      = inputs.get("amount")

        if not validate_card_number(card_number):
            return {"success": False, "error_code": "invalid_card",
                    "message": "Card number failed Luhn validation."}
        if not validate_cvv(cvv, card_number):
            return {"success": False, "error_code": "invalid_cvv", "message": "CVV is invalid."}

        expiry_ok, expiry_msg = validate_expiry(exp_month, exp_year)
        if not expiry_ok:
            return {"success": False, "error_code": "invalid_expiry", "message": expiry_msg}

        amount_ok, amount_msg = validate_amount(
            amount, self.account_data["balance"] if self.account_data else None
        )
        if not amount_ok:
            return {"success": False, "error_code": "invalid_amount", "message": amount_msg}

        result = process_payment(
            account_id=self.account_id,
            amount=amount,
            cardholder_name=inputs.get("cardholder_name", ""),
            card_number=card_number,
            cvv=cvv,
            expiry_month=int(exp_month),
            expiry_year=int(exp_year)
        )

        if result.get("success"):
            self.stage        = Stage.DONE
            self.payment_done = True

        return result

    # ── System Prompt ─────────────────────────────────────────────────────────

    def _system_prompt(self) -> str:
        remaining = MAX_VERIFY_ATTEMPTS - self.verify_attempts
        lines = [
            f"Stage: {self.stage.value}",
            f"Account loaded: {'yes, id=' + str(self.account_id) if self.account_data else 'no'}",
            f"Identity verified: {'YES' if self.verified else 'NO'}",
            f"Verification attempts: {self.verify_attempts}/{MAX_VERIFY_ATTEMPTS} ({remaining} remaining)",
            f"Payment completed: {'yes' if self.payment_done else 'no'}",
        ]
        if self.stage == Stage.LOCKED:
            lines.append("STATUS: LOCKED — direct user to contact support and end conversation.")
        if self.verified and self.account_data:
            lines.append(f"Account balance: Rs.{self.account_data['balance']:,.2f}")

        return SYSTEM_PROMPT.format(
            max_attempts=MAX_VERIFY_ATTEMPTS,
            state_summary="\n".join(f"  - {l}" for l in lines)
        )
