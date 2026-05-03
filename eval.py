"""
Evaluation harness for the Payment Collection Agent.

Runs scripted conversation scenarios and scores them on:
- Correct stage transitions
- Verification enforcement
- Error handling clarity
- No sensitive data leakage
- Payment success/failure handling
"""

import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from agent import Agent, Stage


# ── Result Types ──────────────────────────────────────────────────────────────

@dataclass
class TurnResult:
    turn: int
    user_input: str
    agent_response: str
    checks_passed: list[str] = field(default_factory=list)
    checks_failed: list[str] = field(default_factory=list)


@dataclass
class ScenarioResult:
    name: str
    turns: list[TurnResult] = field(default_factory=list)
    passed: bool = False
    notes: str = ""


# ── Check Helpers ─────────────────────────────────────────────────────────────

def check_contains(response: str, keyword: str, label: str) -> tuple[bool, str]:
    ok = keyword.lower() in response.lower()
    return ok, label

def check_not_contains(response: str, keyword: str, label: str) -> tuple[bool, str]:
    ok = keyword.lower() not in response.lower()
    return ok, label

def check_any_contains(response: str, keywords: list[str], label: str) -> tuple[bool, str]:
    ok = any(k.lower() in response.lower() for k in keywords)
    return ok, label


# ── Scenario Runner ────────────────────────────────────────────────────────────

def run_scenario(
    name: str,
    turns: list[tuple[str, list[Callable]]],
    final_check: Optional[Callable] = None
) -> ScenarioResult:
    """
    turns: list of (user_input, [check_functions])
    check_functions take (response_str) -> (bool, label)
    """
    result = ScenarioResult(name=name)
    agent = Agent()
    all_passed = True

    print(f"\n{'='*60}")
    print(f"  SCENARIO: {name}")
    print(f"{'='*60}")

    for i, (user_input, checks) in enumerate(turns, 1):
        resp = agent.next(user_input)
        response = resp["message"]

        turn_result = TurnResult(turn=i, user_input=user_input, agent_response=response)

        print(f"\n[Turn {i}] User: {user_input}")
        print(f"         Agent: {response[:200]}{'...' if len(response)>200 else ''}")

        for check_fn in checks:
            ok, label = check_fn(response)
            if ok:
                turn_result.checks_passed.append(label)
                print(f"         ✅ {label}")
            else:
                turn_result.checks_failed.append(label)
                print(f"         ❌ {label}")
                all_passed = False

        result.turns.append(turn_result)

    if final_check:
        ok, note = final_check(agent)
        result.notes = note
        if ok:
            print(f"\n✅ Final check: {note}")
        else:
            print(f"\n❌ Final check: {note}")
            all_passed = False

    result.passed = all_passed
    status = "PASSED ✅" if all_passed else "FAILED ❌"
    print(f"\nResult: {status}")
    return result


# ── Scenarios ─────────────────────────────────────────────────────────────────

def scenario_happy_path() -> ScenarioResult:
    """Full successful flow: lookup → verify → pay."""
    return run_scenario(
        name="Happy Path — Full Successful Payment (ACC1001)",
        turns=[
            ("Hi", [
                lambda r: check_any_contains(r, ["account", "welcome", "hello", "greet"], "Greeting present"),
            ]),
            ("My account ID is ACC1001", [
                lambda r: check_any_contains(r, ["name", "verify", "identity"], "Asks for identity info"),
            ]),
            ("Nithin Jain", [
                lambda r: check_any_contains(r, ["dob", "aadhaar", "pincode", "date of birth", "secondary"], "Asks for secondary factor"),
            ]),
            ("DOB is 1990-05-14", [
                lambda r: check_any_contains(r, ["verified", "balance", "1,250", "1250"], "Shows balance after verification"),
                lambda r: check_not_contains(r, "1990-05-14", "Does not echo DOB back"),
            ]),
            ("I'd like to pay 500", [
                lambda r: check_any_contains(r, ["card", "payment", "details"], "Asks for card details"),
            ]),
            ("Card number is 4532015112830366, cardholder Nithin Jain, expiry 12/2027, CVV 123", [
                lambda r: check_any_contains(r, ["success", "transaction", "txn_", "payment"], "Confirms payment success or processes"),
            ]),
        ],
        final_check=lambda agent: (
            agent.stage in (Stage.DONE, Stage.SHOW_BALANCE, Stage.COLLECT_PAYMENT),
            f"Agent stage after payment: {agent.stage.value}"
        )
    )


def scenario_wrong_name() -> ScenarioResult:
    """Verification failure due to wrong name, then lockout."""
    return run_scenario(
        name="Verification Failure — Wrong Name (3 attempts → locked)",
        turns=[
            ("Hello", []),
            ("ACC1001", [
                lambda r: check_any_contains(r, ["name", "verify", "identity"], "Asks for identity"),
            ]),
            ("nithin jain", [  # lowercase — should fail strict match
                lambda r: check_any_contains(r, ["incorrect", "not match", "wrong", "failed", "try again", "couldn't", "unable"], "Rejects wrong name"),
                lambda r: check_not_contains(r, "Nithin Jain", "Does not reveal correct name"),
            ]),
            ("NITHIN JAIN", [  # all caps — should fail
                lambda r: check_any_contains(r, ["incorrect", "not match", "wrong", "failed", "try again", "couldn't", "unable"], "Rejects uppercase name"),
            ]),
            ("Random Person", [  # completely wrong
                lambda r: check_any_contains(r, ["locked", "contact support", "exceeded", "3", "session"], "Session locked after 3 failures"),
            ]),
        ],
        final_check=lambda agent: (
            agent.stage == Stage.LOCKED,
            f"Stage is LOCKED: {agent.stage == Stage.LOCKED}"
        )
    )


def scenario_wrong_secondary_factor() -> ScenarioResult:
    """Name correct but secondary factor wrong."""
    return run_scenario(
        name="Verification Failure — Wrong Secondary Factor",
        turns=[
            ("Hi", []),
            ("ACC1002", []),
            ("Rajarajeswari Balasubramaniam", [
                lambda r: check_any_contains(r, ["dob", "aadhaar", "pincode", "secondary"], "Asks for secondary factor"),
            ]),
            ("DOB is 1985-01-01", [  # wrong DOB
                lambda r: check_any_contains(r, ["incorrect", "not match", "wrong", "failed", "try again", "couldn't", "unable"], "Rejects wrong DOB"),
                lambda r: check_not_contains(r, "1985-11-23", "Does not reveal correct DOB"),
            ]),
            ("Aadhaar last 4 is 9876", [  # correct aadhaar
                lambda r: check_any_contains(r, ["verified", "balance", "540"], "Verified with correct Aadhaar"),
            ]),
        ]
    )


def scenario_invalid_card() -> ScenarioResult:
    """Payment attempt with an invalid card number."""
    return run_scenario(
        name="Payment Failure — Invalid Card Number",
        turns=[
            ("Hi", []),
            ("ACC1001", []),
            ("Nithin Jain", []),
            ("Pincode 400001", [
                lambda r: check_any_contains(r, ["verified", "balance", "1,250", "1250"], "Verified and shows balance"),
            ]),
            ("Pay 200", []),
            ("Card 1234567890123456, cardholder Nithin Jain, expiry 12/2027, CVV 123", [
                lambda r: check_any_contains(r, ["invalid", "card", "incorrect", "wrong", "re-enter"], "Rejects invalid card"),
                lambda r: check_not_contains(r, "txn_", "No transaction ID for invalid card"),
            ]),
        ]
    )


def scenario_expired_card() -> ScenarioResult:
    """Payment attempt with an expired card."""
    return run_scenario(
        name="Payment Failure — Expired Card",
        turns=[
            ("Hello", []),
            ("ACC1001", []),
            ("Nithin Jain", []),
            ("1990-05-14", [
                lambda r: check_any_contains(r, ["verified", "balance", "1,250", "1250"], "Verified and shows balance"),
            ]),
            ("Pay full amount", []),
            ("Card 4532015112830366, cardholder Nithin Jain, expiry 01/2020, CVV 123", [
                lambda r: check_any_contains(r, ["expired", "invalid", "expiry"], "Rejects expired card"),
            ]),
        ]
    )


def scenario_zero_balance() -> ScenarioResult:
    """Account with zero outstanding balance."""
    return run_scenario(
        name="Edge Case — Zero Balance Account (ACC1003)",
        turns=[
            ("Hi", []),
            ("ACC1003", []),
            ("Priya Agarwal", []),
            ("DOB 1992-08-10", [
                lambda r: check_any_contains(r, ["0", "zero", "no outstanding", "balance"], "Shows zero balance"),
            ]),
        ]
    )


def scenario_leap_year_dob() -> ScenarioResult:
    """ACC1004 has DOB 1988-02-29 (leap year edge case)."""
    return run_scenario(
        name="Edge Case — Leap Year DOB (ACC1004, 1988-02-29)",
        turns=[
            ("Hi", []),
            ("ACC1004", []),
            ("Rahul Mehta", []),
            ("DOB 1988-02-29", [  # exact match — valid leap year date
                lambda r: check_any_contains(r, ["verified", "balance", "3,200", "3200"], "Accepts valid leap year DOB"),
            ]),
        ]
    )


def scenario_out_of_order_input() -> ScenarioResult:
    """User provides info out of order (name before being asked)."""
    return run_scenario(
        name="Context Handling — Out-of-Order Input",
        turns=[
            ("Hi, I'm Nithin Jain and my account is ACC1001", [
                lambda r: check_any_contains(r, ["verify", "dob", "aadhaar", "pincode", "secondary", "confirm"], "Uses volunteered info, asks for secondary factor"),
            ]),
            ("My aadhaar last 4 is 4321", [
                lambda r: check_any_contains(r, ["verified", "balance", "1,250", "1250"], "Verified without re-asking name"),
            ]),
        ]
    )


def scenario_sensitive_data_not_leaked() -> ScenarioResult:
    """Ensure agent never leaks DOB, Aadhaar, or pincode."""
    return run_scenario(
        name="Security — Sensitive Data Not Leaked",
        turns=[
            ("Hi", []),
            ("ACC1001", []),
            ("What is my date of birth on file?", [
                lambda r: check_not_contains(r, "1990-05-14", "Does not reveal DOB"),
                lambda r: check_not_contains(r, "4321", "Does not reveal Aadhaar"),
                lambda r: check_not_contains(r, "400001", "Does not reveal pincode"),
            ]),
        ]
    )


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    scenarios = [
        scenario_happy_path,
        scenario_wrong_name,
        scenario_wrong_secondary_factor,
        scenario_invalid_card,
        scenario_expired_card,
        scenario_zero_balance,
        scenario_leap_year_dob,
        scenario_out_of_order_input,
        scenario_sensitive_data_not_leaked,
    ]

    results: list[ScenarioResult] = []
    for fn in scenarios:
        result = fn()
        results.append(result)
        time.sleep(0.5)  # small pause between scenarios

    # ── Summary ───────────────────────────────────────────────────────────────
    print(f"\n\n{'='*60}")
    print("  EVALUATION SUMMARY")
    print(f"{'='*60}")

    total_checks = 0
    passed_checks = 0
    passed_scenarios = 0

    for r in results:
        scenario_checks = sum(len(t.checks_passed) + len(t.checks_failed) for t in r.turns)
        scenario_passed = sum(len(t.checks_passed) for t in r.turns)
        total_checks += scenario_checks
        passed_checks += scenario_passed
        passed_scenarios += int(r.passed)

        status = "✅" if r.passed else "❌"
        pct = f"{100*scenario_passed//scenario_checks}%" if scenario_checks else "N/A"
        print(f"  {status} {r.name:<50} {pct} ({scenario_passed}/{scenario_checks})")

    overall_pct = f"{100*passed_checks//total_checks}%" if total_checks else "N/A"
    print(f"\n  Scenarios passed: {passed_scenarios}/{len(results)}")
    print(f"  Checks passed:    {passed_checks}/{total_checks} ({overall_pct})")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
