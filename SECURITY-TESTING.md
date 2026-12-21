# Peek security test report

**Date:** 21 December 2026

**Result:** Peek was attacked 50 ways, in 6 groups. The first round found 4 problems (2 medium, 2 low). All 4 were fixed and the attacks were run again. Final round: **47 defended, 0 vulnerable, 3 notes on design choices.** No attack reached lock, shutdown, camera or turn-off.

| Round | Code | Attacks | Defended | Problems | Notes |
|---|---|---|---|---|---|
| 1 | commit `01daaf1` | 47 | 39 | 4 | 4 |
| 2, after the fixes | this version | 50 | **47** | **0** | 3 |

Round 2 has 3 more attacks: tricks to get past the new push-address check. One round 1 note, about new alert devices, became a real check that now passes.

## How the tests were run

- The target was a separate copy of Peek on `127.0.0.1:8790`, not the owner's real Peek and never its internet address.
- It used its own empty, temporary data folder with random, throwaway passwords, a PIN and a 2FA secret.
- Lock, shutdown, restart, camera, screenshot and the on-screen notice were replaced with harmless fakes, so no attack could affect the real computer. A log of the fakes was checked afterwards, and no protected action ran.
- The attacks were sent as real HTTP requests by a script, the same way an attacker's tools would send them.
- Each fix also has an automated test. Those tests fail on the old code and pass on the new code (59 tests in total).

**Not covered:** Google sign-in on ngrok (ngrok's own service), attacks on the phone itself, and malware already running as the owner on the PC. A program running as the owner can read the same files Peek can, so no app can fully protect against that.

## Results (round 2)

### 1. Login (11 attacks: 10 defended, 1 note)

| Attack | Result |
|---|---|
| Use 20 private API routes with no session or a forged one | Defended (401 every time) |
| Guess the password 5 times, then try the **right** password | Defended: locked out (429), even for the right password |
| Right password with a guessed 2FA code | Defended |
| Replay a 2FA code that was already used | Defended |
| SQL injection, NoSQL operators and wrong data types in the login form | Defended (fixed: F3) |
| Steal the session cookie with JavaScript or over plain HTTP | Defended: HttpOnly, Secure, SameSite=Lax |
| Guess a session token | Defended: 256-bit random token |
| Reuse a session after logging out | Defended |
| Keep using a stolen session after "log out all" | Defended |
| Steal the database file and read the secrets | Defended: tokens stored as SHA-256, password as scrypt, 2FA secret encrypted (Windows DPAPI) |
| One lockout shared by everyone | Note: by design (see below) |

### 2. PIN and 2FA gates (9 attacks: all defended)

| Attack | Result |
|---|---|
| Lock the PC with a session but no PIN | Defended |
| Send the PIN as a list or an object | Defended |
| Guess the PIN with a stolen session | Defended: 5 wrong PINs log that device out |
| Shut down with the right PIN but no 2FA code | Defended |
| Shut down with a guessed 2FA code | Defended |
| Put a command in the power action | Defended (400) |
| Turn Peek off with a guessed code | Defended |
| Export evidence with the wrong password | Defended |
| Did any attack reach lock, power, camera or turn-off? | No |

### 3. Cross-site attacks and headers (12 attacks: all defended)

- **CSRF:** these were all blocked (403):
  - a text/plain form post
  - a URL-encoded login form
  - JSON sent from an evil Origin
  - a request marked `Sec-Fetch-Site: cross-site`

  A cross-site DELETE is stopped because no CORS access is allowed.
- **CORS:** another website can't read private data with the user's cookie.
- **Headers:** `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff` and `no-referrer` are on every page. Private API data is sent with `no-store`.
- **XSS:** the CSP has no `unsafe-inline`, and each page load gets a new nonce.
- **Hidden pages and errors:** the API docs (`/docs`, `/openapi.json`) are off, HTTP TRACE is refused, and no stack traces leak.

### 4. Injection and file access (8 attacks: 7 defended, 1 note)

| Attack | Result |
|---|---|
| Path traversal out of `/static` (11 variants, including Windows backslashes and double encoding) | Defended |
| Read or delete files through the intruder photo ID | Defended (404) |
| SQL injection in query parameters | Defended: parameterised queries, typed inputs |
| `hours=nan` in the chart API | Defended (fixed: F4) |
| Stored XSS through the watched-apps list | Defended: strict name filter |
| Stored XSS in the phone app | Defended: server text is only shown with `textContent` |
| Fake the visitor's IP in alerts with `X-Forwarded-For` | Note: only possible from the PC itself |
| Send a 20 MB login request | Defended (rejected in 0.2 s) |

### 5. Push notifications (6 attacks: all defended)

| Attack | Result |
|---|---|
| Register an attacker's server, or an internal address, as a "phone" | Defended (fixed: F1). The PC sent it 0 requests |
| Fake push address: `https://10.0.0.1/x` | Defended |
| Fake push address: `https://fcm.googleapis.com.evil.example/x` | Defended |
| Fake push address: `https://user:pw@fcm.googleapis.com/x` | Defended |
| Is the owner told when a new device starts getting alerts? | Defended (fixed: F2). An alert goes to the owner's phones |
| After "log out all", does an attacker's device still get alerts? | Defended (fixed: F2). 1 alert device before, 0 after |

### 6. Tamper-evident log and evidence (4 attacks: 3 defended, 1 note)

| Attack | Result |
|---|---|
| Secretly edit an old event in the database | Defended: caught by the seal check |
| Secretly delete an event from the middle | Defended: caught |
| Forge the exported evidence file | Defended: the genuine file passes, the forged one fails the offline verifier |
| Cut off the newest events | Note: the PC check alone can't see this, but the phone's saved signed checkpoints catch it (US31 design) |

## Problems found in round 1, and how they were fixed

### F1. Push alerts could be sent to any server (medium) - fixed
**What happened:** `/api/push/subscribe` accepted any address. Someone with a stolen session could register their own server as a "phone". From then on, the PC sent every alert to that server, including wrong-password alerts, intruder alerts and log checkpoints. The address could also be inside the owner's home network, so the PC could be made to send requests there (SSRF).
**Fix (`pcguardian/push.py`):**
- Only `https://` addresses of the real push services are accepted: Google, Apple, Mozilla and Microsoft.
- Addresses with a login part or an unusual port are refused.
- Look-alike hosts such as `fcm.googleapis.com.evil.example` are refused.
- The keys must be short strings.
- Subscriptions saved before this fix are checked again before each send, and removed if they fail.

**Test:** `test_sec_f1_*`.

### F2. "Log out all" left alert subscriptions in place (medium) - fixed
**What happened:** "Log out all" ended every session, but every device that gets alerts stayed registered. An attacker kept getting alerts after the owner thought everyone was removed. A new alert device was also only noted in the timeline, with no alert sent.
**Fix (`pcguardian/web.py`):**
- "Log out all" now also removes every push subscription, and the confirmation message says so.
- A new alert device sends the owner an alert: "Notifications turned on for a new device… If this wasn't you, tap Log out all".

**Test:** `test_sec_f2_*`.

### F3. Odd request bodies crashed the request (low) - fixed
**What happened:** a body that is valid JSON but not an object (for example `[]`, `"x"` or `12`) gave a 500 error on login, power, settings and the push routes. These login attempts didn't count toward the lockout or trigger an alert.
**Fix:** one helper (`_json_obj`) now reads every JSON body and treats anything that isn't an object as an empty form. A login attempt like this now counts as a wrong try.
**Test:** `test_sec_f3_*`.

### F4. `hours=nan` crashed the chart request (low) - fixed
**What happened:** `/api/metrics?hours=nan` gave a 500 error. It needed a valid session, and nothing leaked.
**Fix:** numbers that aren't finite now fall back to the default of 24 hours.
**Test:** `test_sec_f4_metrics_odd_numbers`.

## Notes (by design, no change needed)

- **One lockout for everyone:** Peek has a single lockout, not one per IP. This stops brute force spread across many IP addresses. The cost is that someone who is already past Google sign-in could keep the owner locked out for a while.
- **Faked IP in alerts:** a program running on the PC itself can put a fake IP in an alert. Through ngrok, the real IP is always the last hop, and alerts are shown as plain text.
- **Cutting off the newest events:** the PC alone can't detect this. The owner's phone can, because it keeps signed checkpoints.

## Run the attacks yourself

The attack lab is in [`security/`](security/). It never touches your real Peek, your `config.json` or your `data/` folder.

Open two terminals in the Peek folder.

```bash
# Terminal 1: start the lab (an isolated copy on 127.0.0.1:8790)
.venv\Scripts\python security\lab_server.py        # Mac/Linux: .venv/bin/python security/lab_server.py

# Terminal 2: run every attack (takes about 2 minutes)
.venv\Scripts\python security\attacks.py           # Mac/Linux: .venv/bin/python security/attacks.py
```

Each attack prints `DEFENDED`, `VULNERABLE` or `NOTE`. The results are also saved to `security/results.json`. Stop the lab with `Ctrl+C` when you are done.
