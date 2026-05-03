# Payment Collection Agent

A conversational agent that collects payments over chat — looks up accounts, verifies identity, and processes card payments. Built with gemini-3-flash-preview and a thin Python state layer on top.

---

## Setup

You'll need Python 3.10+ and a Gemini API key from [aistudio.google.com](https://aistudio.google.com).

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=your_key_here
```

Then run it:

```bash
python cli.py           # normal mode
python cli.py --debug   # prints every tool call and API response
```

To run the automated eval:

```bash
python eval.py
```

If you're having trouble with the API, run `python debug.py` first. It hits the endpoints directly and shows you exactly what's coming back.

---

## How it works

The agent is a loop: Gemini handles the conversation and decides when to call a tool, Python executes the tool and enforces the rules. Gemini never directly touches the API, everything goes through Python first.

There are three tools:

- `lookup_account` — calls the lookup API, stores account data privately, returns a safe subset to Gemini
- `verify_identity` — pure Python, no API call. Does a strict string match on name + one secondary factor (DOB, Aadhaar last 4, or pincode). Counts retries and locks the session after 3 failures.
- `process_payment` — validates card details in Python first, then calls the payment API

The reason verification lives in Python rather than the prompt is that LLMs are bad at strict case sensitive matching. "nithin jain" and "Nithin Jain" look equivalent to a model. Doing it in Python means no fuzzy matching ever slips through regardless of how Gemini reasons.

Similarly, card validation (Luhn check, CVV length, expiry) runs in Python before hitting the API. The payment API seems to be doing its own server side validation too and returns specific 422 error codes, so there are effectively two layers. The Python layer catches obvious bad inputs before a network call is made; the API is kinda the authoritative final check.

State (current stage, verification status, attempt count) gets reinjected into the system prompt on every turn rather than relying on Gemini remembering it from earlier in the conversation. This keeps behaviour consistent across long sessions.

---

## Files

```
agent.py        core Agent class — the loop, tool dispatch, state management
tools.py        HTTP wrappers for the lookup and payment APIs
validators.py   Luhn, CVV, expiry, amount, DOB validation (pure Python)
cli.py          terminal interface
eval.py         automated test scenarios
debug.py        standalone API connectivity checker
```

---

## Sample conversations

### Happy path

```
Agent: Hi! Could you share your account ID to get started?
User:  ACC1001
Agent: Thanks. Could you confirm your full name?
User:  Nithin Jain
Agent: And your date of birth, Aadhaar last 4, or pincode?
User:  1990-05-14
Agent: Verified. Your outstanding balance is ₹1,250.75. How much would you like to pay?
User:  500
Agent: Sure. Card number, cardholder name, expiry, and CVV?
User:  4532015112830366, Nithin Jain, 12/2027, 123
Agent: Payment of ₹500.00 processed. Transaction ID: txn_1762510325322_l1fl4oy. Thanks!
```

### Verification failure

```
Agent: Could you confirm your full name?
User:  nithin jain
Agent: That doesn't match what we have. 2 attempts remaining.
User:  NITHIN JAIN
Agent: Still no match. 1 attempt remaining.
User:  Nithin Kumar
Agent: Couldn't verify your identity after 3 attempts. Session locked — please contact support.
```

### Expired card

```
User:  4532015112830366, Nithin Jain, 01/2020, 123
Agent: That card has expired. Could you try a different one?
```

### Leap year DOB (ACC1004)

```
User:  1988-02-29
Agent: Verified. Your outstanding balance is ₹3,200.50.
```

1988 is a leap year so this is a valid date. The validator uses `datetime.strptime` which handles it correctly — a date like 1987-02-29 would be rejected before it even reaches verification.

---

## Design decisions and tradeoffs

A rule based approach would be fully deterministic and cheap, but breaks the moment a user says something slightly offscript. Gemini handles natural variation well; the Python layer makes sure it can't bend the rules that matter.

One tradeoff worth noting: account data (DOB, Aadhaar, pincode) is passed to Gemini in the tool result so it can generate helpful error messages after a failed verification attempt. In production you'd want a server side token instead; Gemini calls `verify(token, name, dob)` and never sees the raw data. For this scope, the prompt instruction to never reveal it is sufficient.

The retry limit (3 attempts) locks the session rather than the account. That's a limitation of not having a write API a real system would flag the account. The session lock is the strongest enforcement available here.

---

## API notes

The base URL in the assignment PDF (`/openapi/api/...`) was incorrect. The actual endpoints are at `/api/lookup-account` and `/api/process-payment` discovered by testing different path variations.

---

## Evaluation

`eval.py` runs 9 scripted scenarios and checks keyword presence in each response:

- full happy path
- wrong name three times -> session lock
- wrong secondary factor then correct one
- invalid card number (Luhn fail)
- expired card
- zero balance account (ACC1003)
- leap year DOB (ACC1004, 1988-02-29)
- user volunteers info out of order
- sensitive data (DOB, Aadhaar, pincode) never echoed back

The main known weakness is ambiguous payment amounts like "pay everything" may or may not get parsed as the full balance depending on how Gemini interprets it in that turn. Everything else is fairly robust.

---

## What I'd improve with more time

The sensitive data architecture is the most important one; move verification server side so the model never sees raw DOB/Aadhaar/pincode. 