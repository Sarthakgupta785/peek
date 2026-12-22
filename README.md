<div align="center">

# 👁️ Peek

**Your computer, in your pocket.**
See what your PC is doing from your phone, get an alert the moment something happens, and act on it: lock it, take a screenshot, or shut it down.

![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-2563eb)
![Self-hosted](https://img.shields.io/badge/self--hosted-your%20PC%20only-16a34a)
![Cost](https://img.shields.io/badge/cost-free-16a34a)
![Tests](https://img.shields.io/badge/automated%20tests-60%20passing-16a34a)
![Attack tested](https://img.shields.io/badge/attack%20tested-50%20attacks%2C%200%20open%20problems-16a34a)
![License](https://img.shields.io/badge/license-MIT-64748b)

[**Install**](INSTALL.md) · [**Try the demo**](#-try-it-first-with-made-up-data) · [Features](#-what-peek-does) · [Security](#%EF%B8%8F-security-by-design) · [Attack tested](#-tested-by-cyberattacks) · [FAQ](#-faq) · [Roadmap](#%EF%B8%8F-roadmap)

<img src="docs/media/peek.webp" width="800" alt="Someone types a wrong password on a laptop. The webcam light turns on, Peek takes a photo, and the owner sees it on their phone.">

<sub>A 3D re-creation with demo data, not real footage. <a href="docs/media/CREDITS.md">Credits</a></sub>

</div>

---

## Why Peek

You leave your laptop at home, in a hostel room or at the office. Was it turned on while you were away? Did someone open WhatsApp, or guess your password? Peek answers those questions on your phone, live.

- **🔒 Private.** Peek runs on *your* computer. Your data stays in a file on that computer. There is no Peek server, no account and no cloud.
- **💸 Free.** It's built on Python, ngrok's free plan and your browser's own push notifications.
- **📱 No app store.** Peek is a web app (PWA). Open the link on your phone and add it to your home screen.
- **🛡️ Locked down.** Google sign-in limited to your Gmail, then your Peek password, then a 2FA code, then a PIN for risky actions.

> Peek is for **your own** computer. If other people use it, tell them it's monitored. Peek shows "This PC is monitored" after every sign-in.

<div align="center">
<img src="docs/media/phones.png" width="900" alt="Four Peek screens on a phone: an alert that someone typed a wrong password, the intruder photo, the timeline, and the actions page.">

<sub>The real app, showing demo data: the alert, the intruder photo, the timeline and the actions.</sub>
</div>

## 🎬 Try it first, with made-up data

You don't need an ngrok account, a password or a phone. This opens the real Peek screens in your browser with an invented PC. You need Python 3.10 or newer and Git.

**Windows**

```powershell
git clone https://github.com/Sarthakgupta785/peek.git
cd peek
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python demo.py
```

**macOS and Linux**

```bash
git clone https://github.com/Sarthakgupta785/peek.git
cd peek
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demo.py
```

The demo PIN is `2468`. Lock, screenshot and camera are harmless fakes in the demo, and everything it stores is deleted when you stop it with `Ctrl+C`.

## 🚀 Install in 15 to 20 minutes

| | |
|---|---|
| **With Claude Code** (easiest) | Type `install https://github.com/Sarthakgupta785/peek` in Claude Code. Claude does the setup. You type your passwords yourself, so Claude never sees them. |
| **By yourself** | Run `setup.bat` on Windows, or `bash setup.sh` on Mac and Linux. Then connect your phone with ngrok. |

👉 The full step-by-step guide is in **[INSTALL.md](INSTALL.md)**. It covers Windows, Mac and Linux, with or without Claude.

Beta testers: see [TESTING.md](TESTING.md). AI assistants: follow [skills/install-peek/SKILL.md](skills/install-peek/SKILL.md).

## ✨ What Peek does

### See

| | |
|---|---|
| **Overview** | Computer name, uptime, "someone is using it now" or "idle for 12 min", CPU, RAM, disk, battery, the top apps, and which watched apps are open |
| **Charts** | CPU, RAM and network for the last 6 hours, 24 hours or 7 days |
| **Timeline** | Every event, newest first, sealed so nobody can quietly change it |
| **Screenshot** | All monitors, end-to-end encrypted. Only your phone can open it |
| **Camera photo** | One webcam photo, end-to-end encrypted |

### Get alerted

Peek sends a push notification when:
- the PC turns on, along with how it was last shut down (normal, restart, or power cut or crash)
- it wakes from sleep, and how long it slept
- a watched app opens or closes (for example WhatsApp or Chrome)
- someone types a wrong Peek password, a new device logs in, or a new device starts receiving your alerts
- someone types a wrong password on the **Windows lock screen**. Peek also takes **intruder photos** with the webcam.

### Act

| Action | What it needs |
|---|---|
| Lock the screen | Your PIN |
| Screenshot or camera photo | Your PIN |
| Shut down or restart (you can cancel it) | Your PIN and a fresh 2FA code |
| Turn Peek off | A fresh 2FA code |
| Export the evidence file | Your password and a fresh 2FA code |

**Every remote action is shown on the PC.** A notice tells whoever is at the PC what was done and from which device. If Peek can't show that notice, it refuses to do the action.

### What makes Peek different

- **🧾 Tamper-evident log.** Every event is chained with a secret key, and your phone keeps signed checkpoints. If anyone edits, deletes, inserts or reorders an event, or cuts off the newest events, Peek reports it. Check it any time with `verify-log`.
- **📦 Evidence export anyone can check.** One ZIP holds the events, the signed checkpoints and a small verifier script. Anyone, such as a teacher, a hostel warden or the police, can check it offline with plain Python. If the file has been changed, the check says **NOT TRUSTWORTHY**.
- **🎓 Exam safe.** Before an online exam, run `pause-peek` and nothing of Peek or ngrok runs until you resume it. If an exam app (Safe Exam Browser or proctoring software) starts while Peek is running, Peek switches the remote link off and refuses screenshots until the exam app closes.
- **👀 Idle detection without spying.** Peek only reads *how long ago* a key was pressed. It never records what was typed.

### Works on

| Feature | Windows | macOS | Linux desktop | Docker (Linux) |
|---|:-:|:-:|:-:|:-:|
| Stats, charts, watched apps, wake and boot alerts, push | ✅ | ✅ | ✅ | ✅ |
| Tamper-evident log and evidence export | ✅ | ✅ | ✅ | ✅ |
| Idle detection | ✅ | ✅ | — | — |
| Camera photo and intruder photos | ✅ | ✅ | — | — |
| Shut down and restart (with cancel) | ✅ | ✅ | — | — |
| Secrets encrypted at rest | ✅ DPAPI | ✅ Keychain | — | — |
| Screenshot | ✅ | ✅ (needs Screen Recording permission) | — | — |
| Lock screen | ✅ | ✅ (sleeps the display) | — | — |
| Why it last shut down | ✅ (Event Log) | ✅ (shutdown cause) | — | — |

**Why not Docker on Windows or Mac?** Docker Desktop runs containers inside a hidden Linux VM. A container there sees the VM, not your computer, so use the normal install on those systems.

## 🧱 How it works

```
 Your phone (PWA)  ──HTTPS──▶  ngrok + Google sign-in (only your Gmail)  ──▶  Peek on 127.0.0.1
        ▲                                                                       │
        └──────────── encrypted push alerts (Google / Apple / Mozilla / Microsoft) ◀┘
```

- Peek is a small Python server (FastAPI) that listens **only on 127.0.0.1**, so nothing on your network can reach it directly.
- ngrok gives it a private HTTPS address. Google sign-in, limited to your Gmail, stands in front of that address before any request reaches Peek.
- Data is kept in a SQLite file on your PC. Peek starts at login with no window and restarts itself if it stops.

## 🛡️ Security by design

| Layer | What protects you |
|---|---|
| **Getting in** | Google sign-in (only your Gmail), then your Peek password, then an authenticator (2FA) code |
| **Passwords and codes** | The password and PIN are stored as salted scrypt hashes. A 2FA code works only once. After 5 wrong tries, logins lock for 5 minutes, then 30 minutes, then 2 hours |
| **Risky actions** | A PIN for lock, screenshot and camera. 5 wrong PINs log that device out. Shutdown, restart and turning Peek off also need a fresh 2FA code |
| **Sessions** | A 256-bit random cookie (HttpOnly, Secure, SameSite=Lax), stored only as a hash. "Log out all" ends every session and turns notifications off on every device |
| **Your data** | Screenshots and photos are end-to-end encrypted. Secrets are encrypted at rest (Windows DPAPI or the macOS Keychain) |
| **Web attacks** | A strict Content Security Policy with nonces, CSRF checks, no CORS, anti-clickjacking headers and `no-store` caching |
| **Alerts** | Alerts only go to real push services (Google, Apple, Mozilla, Microsoft). You get an alert when a new device starts receiving them |
| **Transparency** | Every remote action is shown on the PC. Every event goes into the tamper-evident log |
| **Your repo** | `config.json`, `data/` and `guardian.log` are never committed. A pre-push check scans for secrets and runs the tests before every push |

## 🧪 Tested by cyberattacks

Peek wasn't only reviewed on paper. **It was attacked.** On 21 December 2026, a script ran 50 real attacks against an isolated copy of Peek with throwaway passwords. In that copy, lock, shutdown and camera were replaced with harmless fakes.

| Round | Attacks | Defended | Problems | Design notes |
|---|:-:|:-:|:-:|:-:|
| Round 1 | 47 | 39 | 4 (2 medium, 2 low) | 4 |
| **Round 2, after the fixes** | **50** | **47** | **0** | 3 |

**No attack reached lock, shutdown, camera or turn-off, in either round.**

<details>
<summary><b>What was attacked</b> (click to open)</summary>

- **Login:**
  - password brute force, including the right password tried after the lockout
  - guessed and replayed 2FA codes
  - SQL and NoSQL injection
  - cookie theft
  - forged, reused and logged-out sessions
  - a stolen database file
- **PIN and 2FA gates:**
  - PIN brute force
  - shutdown without a 2FA code, or with a guessed one
  - a command injected into the power action
  - turning Peek off remotely
- **Cross-site attacks:**
  - CSRF in 5 forms
  - CORS data theft
  - clickjacking
  - XSS with no nonce
  - cached private data
  - hidden API docs
  - stack-trace leaks
- **Files and injection:**
  - 11 path-traversal variants
  - photo IDs used to reach other files
  - SQL injection in query parameters
  - stored XSS
  - `NaN` inputs
  - a 20 MB request
- **Push alerts:**
  - sending alerts to an attacker's server (SSRF)
  - look-alike push addresses
  - keeping access after "log out all"
- **Evidence:**
  - editing or deleting events in the database
  - forging the exported evidence file

</details>

**What round 1 found, and how it was fixed:**

| # | Severity | Problem | Fix |
|---|---|---|---|
| F1 | Medium | With a stolen session, alerts could be sent to any server, including addresses inside your home network | Alerts now go only to the real push services |
| F2 | Medium | "Log out all" didn't remove alert devices, and a new alert device didn't notify you | "Log out all" now removes them all, and a new device sends you an alert |
| F3 | Low | A login body that isn't a JSON object crashed the request and didn't count toward the lockout | It now counts as a wrong try |
| F4 | Low | `hours=nan` crashed the chart request | Numbers that aren't finite are rejected |

Each fix has an automated test that fails on the old code and passes on the new code.

📄 The full report, with every attack, its result and the design notes, is in **[SECURITY-TESTING.md](SECURITY-TESTING.md)**. You can run the same attacks yourself with the lab in [`security/`](security/). It never touches your real Peek.

## 🧰 Everyday use

| Task | Windows | macOS / Linux |
|---|---|---|
| Change the password | `set-password.bat` | `./set-password.sh` |
| Set the PIN, 2FA and screenshot key | `set-pin.bat`, `setup-2fa.bat`, `screen-key.bat` | the same names ending in `.sh` |
| Pause for an exam, then resume | `pause-peek.bat`, then `resume-peek.bat` | `.sh` versions |
| Turn on intruder photos | Right-click `enable-intruder-photos.bat`, then **Run as administrator** | `enable-intruder-photos.sh` |
| Check the log for tampering | `verify-log.bat` | `./verify-log.sh` |
| See logs | `guardian.log` in the folder | the same |
| Update | See [INSTALL.md → Update Peek](INSTALL.md) | the same |
| Uninstall | `powershell -ExecutionPolicy Bypass -File uninstall.ps1` | `bash uninstall.sh` |

Changing the password logs out every device.

### Docker (Linux servers only)

```bash
docker compose up -d --build
docker compose exec guardian python guardian.py --set-password
```

The image doesn't include ngrok. Run ngrok on the host with Google sign-in in front of it, and never expose the port without that sign-in. The compose file uses `network_mode: host` and `pid: host`, so the container sees the host's network and processes.

<details>
<summary><b><code>config.json</code> settings</b> (click to open)</summary>

This file is created on the first run. Edit it, then restart Peek.

| Key | Default | Meaning |
|---|---|---|
| `port` | `8765` | Local port. Run `setup-remote` again if you change it |
| `watched_apps` | per OS | Apps that send open and close alerts. You can also edit this list in Settings |
| `metrics_interval_seconds` | `30` | How often stats are saved |
| `process_poll_seconds` | `3` | How often watched apps are checked |
| `startup_delay_seconds` | `20` | Wait time after boot before monitoring starts |
| `metrics_retention_days` / `events_retention_days` | `30` / `180` | How long history is kept |
| `startup_notice` | `true` | Shows "This PC is monitored" after sign-in (never during an exam app) |
| `push_contact` | `mailto:pc-guardian@example.com` | Contact sent to push services (VAPID) |

**How app names match:** `whatsapp` matches `WhatsApp.exe` and `WhatsApp.Root.exe`. `chrome` matches `chrome.exe` but **not** `chromedriver.exe`. To find the exact name, use **Settings → Find a running app**.

</details>

## ⚠️ Known limits

- **Windows Fast Startup:** with Fast Startup on, a "shut down" is really hibernation. You get "Peek started (wasn't running for X)" instead of "PC turned on".
- **No alert during shutdown:** a shutdown can't be alerted while it happens. You find out how it shut down on the next start.
- **iPhone:** notifications need iOS 16.4 or newer and the home-screen app.
- **Charts:** Chart.js is loaded from a public CDN (jsDelivr). Only the library is downloaded, and none of your data is sent.
- **Malware on the PC:** malware already running as you can read what Peek can read. No app can fully protect against that.

## ❓ FAQ

**Is this spyware?**
No. Peek is for a computer you own, and it doesn't hide. It shows "This PC is monitored" after every sign-in, and every remote action appears on the PC's screen. If that notice can't be shown, Peek refuses the action. It never records what you type. Don't install it on someone else's computer.

**Why does it use ngrok and Google sign-in?**
Your phone has to reach your PC from anywhere. ngrok does that without opening a port on your router, and it puts Google sign-in, limited to your Gmail, in front of Peek. Peek itself listens only on `127.0.0.1`.

**Can ngrok see my data?**
ngrok carries the connection, so it could technically see the dashboard pages. Screenshots and photos are different: once you set the screenshot key, they're encrypted on your PC and only your phone can open them.

**Does it work when the PC is off or offline?**
No. The PC has to be on and connected to the internet for Peek to reach your phone.

## 🗺️ Roadmap

- **Next:**
  - a face check before risky actions
  - USB device alerts
  - a warning when the disk isn't encrypted
  - Away Mode, which flags any activity while you're away
- **Analytics:**
  - daily and weekly reports
  - screen time per app
  - data used per day
  - uptime history
- **More alerts:**
  - new Wi-Fi networks
  - unknown devices on your Wi-Fi
  - changes in chosen folders
  - new apps or startup programs
- **Extras:**
  - a local AI "while you were away" summary
  - a health score and SMART disk warnings
  - closing an app remotely
  - Wake-on-LAN
  - several computers in one dashboard

## 📄 License

MIT. See [LICENSE](LICENSE).
