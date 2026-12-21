# Install Peek: the easy guide

Peek lets you check on **your own computer** from **your phone**. It's free and takes about **15 to 20 minutes**.

Your data stays on your computer. Nobody else, including the person who shared Peek with you, can see it.

> If other people use this computer, tell them it is monitored.

---

## Before you start

Have these ready:

- [ ] Your computer and phone
- [ ] A **Google account**
- [ ] A free **ngrok account**: [sign up here](https://dashboard.ngrok.com/signup) with "Continue with Google"
- [ ] **Google Authenticator** or **Microsoft Authenticator** installed on your phone

---

## Choose how to install

| | **A. With Claude Code** | **B. By yourself** |
|---|---|---|
| Best for | Beginners | People who like to see each step |
| Time | About 15 minutes | About 20 minutes |
| You need | A Claude account (Pro or higher) | Nothing extra |
| Who types the commands | Claude, except your secrets | You |
| Jump to | [Path A](#path-a-install-with-claude-code) | [Mac](#install-on-mac), [Windows](#install-on-windows) or [Linux](#install-on-linux) |

Both paths end with the same Peek. You can switch from A to B at any point.

---

## Path A: install with Claude Code

Claude Code is an AI assistant that can run commands on your computer for you. It checks what your computer already has, runs the setup for you, and checks each step worked.

### Step 1: Get Claude Code

Use either one:

- **Claude desktop app:** download it from [claude.ai/download](https://claude.ai/download), sign in, and open the **Code** tab.
- **Terminal:** follow the install steps at [code.claude.com/docs](https://code.claude.com/docs), then type `claude` in a terminal.

### Step 2: Ask Claude to install Peek

Paste this into Claude Code:

```
install https://github.com/Sarthakgupta785/peek
```

Claude downloads Peek and follows the steps in [`skills/install-peek/SKILL.md`](skills/install-peek/SKILL.md). It gives you one step at a time and waits for you before it moves on.

**Optional:** add Peek as a plugin. Then "install Peek", "update Peek" and "Peek isn't working" work from any folder:

```
/plugin marketplace add Sarthakgupta785/peek
/plugin install peek@peek
```

### What Claude does, and what you do

| Claude does | You do |
|---|---|
| Checks your system and installs Python and ngrok (it asks first) | Click **Allow** or **Yes** when your computer asks |
| Downloads Peek and runs setup | Create a free ngrok account and copy your domain |
| Starts Peek and checks it is running | Type your **password, PIN, 2FA code, ngrok token and screenshot key** in your own terminal window |
| Checks that your phone address works | Finish on your phone ([see below](#finish-on-your-phone)) |

**Claude never sees your secrets.** It opens a separate window for every step that asks for one, and it does not read that window. Never paste a password, PIN, code, token or key into the Claude chat.

When Claude finishes, it gives you a checklist and your phone link. Then go to **[Finish on your phone](#finish-on-your-phone)**.

---

## Path B: install by yourself

Follow the steps for your computer. Every command is copy and paste.

---

## Install on Mac

### Step 1: Install the tools

Open **Terminal** (press `Cmd + Space`, type `Terminal`, press Enter), then paste:

```bash
brew install python ngrok/ngrok/ngrok
```

If it says `brew: command not found`, install [Homebrew](https://brew.sh) first, then run the line again.

### Step 2: Download Peek

1. Open [the Peek page](https://github.com/Sarthakgupta785/peek).
2. Click the green **Code** button, then **Download ZIP**.
3. Open the ZIP from Downloads.
4. Rename the new folder from `peek-main` to `peek`.
5. Move it into your **Home** folder (the one with your name).

### Step 3: Set up Peek

Paste these in Terminal:

```bash
cd ~/peek
bash setup.sh
```

Choose a **dashboard password** when asked. Nothing appears while you type; that's normal.
### Step 4: Connect your phone

```bash
./setup-remote.sh
```

It asks for three things:

1. **Token:** copy it from [your ngrok token page](https://dashboard.ngrok.com/get-started/your-authtoken).
2. **Domain:** copy it from [your ngrok domains page](https://dashboard.ngrok.com/domains).
3. **Gmail:** the Google account you will use on your phone.

### Step 5: Add the security locks

Run these one at a time:

```bash
./setup-2fa.sh
```

Scan the QR code with your authenticator app, then type the 6-digit code.

```bash
./set-pin.sh
```

Choose a 4 to 8 digit PIN.

```bash
./screen-key.sh
```

Keep this window open. You will type this key into your phone in the last step.

### Step 6: Allow screen and camera

```bash
./mac-permissions.sh
```

Follow what it says on screen, and click **Allow** whenever macOS asks.

Now go to **[Finish on your phone](#finish-on-your-phone)**.

---

## Install on Windows

### Step 1: Install the tools

1. Install [Python](https://www.python.org/downloads/). On the first screen, tick **Add python.exe to PATH**.
2. Open **PowerShell** from the Start menu and paste:

   ```powershell
   winget install Ngrok.Ngrok
   ```

3. **Close PowerShell, open it again**, and paste:

   ```powershell
   ngrok update
   ```

### Step 2: Download Peek

1. Open [the Peek page](https://github.com/Sarthakgupta785/peek).
2. Click the green **Code** button, then **Download ZIP**.
3. Right-click the ZIP and choose **Extract All**.
4. Rename the new folder from `peek-main` to `peek`.
5. Move it somewhere permanent, like `C:\peek`.

### Step 3: Set up Peek

Open the `peek` folder and double-click **`setup.bat`**.

Choose a **dashboard password** when asked. Nothing appears while you type; that's normal.
If it can't create the startup task, right-click `setup.bat` and choose **Run as administrator**.

### Step 4: Connect your phone

Double-click **`setup-remote.bat`**. It asks for three things:

1. **Token:** copy it from [your ngrok token page](https://dashboard.ngrok.com/get-started/your-authtoken). Right-click pastes it.
2. **Domain:** copy it from [your ngrok domains page](https://dashboard.ngrok.com/domains).
3. **Gmail:** the Google account you will use on your phone.

### Step 5: Add the security locks

Double-click these one at a time:

1. **`setup-2fa.bat`**: scan the QR code with your authenticator app, then type the 6-digit code.
2. **`set-pin.bat`**: choose a 4 to 8 digit PIN.
3. **`screen-key.bat`**: keep this window open. You will type this key into your phone in the last step.

### Step 6 (optional): Turn on intruder photos

Right-click **`enable-intruder-photos.bat`**, choose **Run as administrator**, then sign out of Windows and back in.

Now continue below.

---

## Install on Linux

Works on desktop Linux with systemd, such as Ubuntu, Debian or Fedora. Some features differ by system: see [the feature table](README.md#feature-support-by-platform).

### Step 1: Install the tools

```bash
sudo apt install python3 python3-venv git
sudo snap install ngrok
```

On Fedora use `sudo dnf install python3 git`. If you have no `snap`, get ngrok from [ngrok's download page](https://ngrok.com/download).

### Step 2: Download Peek

```bash
git clone https://github.com/Sarthakgupta785/peek.git ~/peek
cd ~/peek
```

### Step 3: Set up Peek

```bash
bash setup.sh
```

Choose a **dashboard password** when asked. Peek now starts every time you sign in.

### Step 4: Connect your phone and add the locks

Run these one at a time, the same way as on a Mac ([Step 4 and Step 5 above](#step-4-connect-your-phone)):

```bash
./setup-remote.sh
./setup-2fa.sh
./set-pin.sh
./screen-key.sh
```

**Linux server with no screen?** Use Docker instead: see [the README](README.md#docker-linux-servers-only).

Now continue below.

---

## Finish on your phone

1. Open your `https://....ngrok-free.dev` address. Use **Safari** on iPhone or **Chrome** on Android.
2. Tap **Visit Site**, sign in with Google, then enter your Peek password and 6-digit code.
3. Add Peek to your home screen:
   - **iPhone:** tap Share, then **Add to Home Screen**.
   - **Android:** tap the three dots, then **Install app**.
4. **Open Peek from the new icon** and sign in again if asked.
5. Go to **Settings**, then **Notifications**, tap **Turn on**, then **Send test**.
6. In **Settings**, then **Screenshot encryption**, type your key and save it.

**You're done.** Peek now starts by itself whenever you sign in to your computer.

---

## Everyday use

| I want to | On Mac | On Windows |
|---|---|---|
| **Pause before an online exam** | `./pause-peek.sh` | Double-click `pause-peek.bat` |
| **Turn Peek back on** | `./resume-peek.sh` | Double-click `resume-peek.bat` |
| Change my password | `./set-password.sh` | Double-click `set-password.bat` |
| Change my PIN | `./set-pin.sh` | Double-click `set-pin.bat` |
| Remove Peek | `bash uninstall.sh` | Run `uninstall.ps1` with PowerShell |

---

## If something goes wrong

| Problem | Fix |
|---|---|
| `python` or `ngrok` not found | Close the terminal, open it again, and retry |
| Phone says "Your PC is offline" | Make sure the computer is on, signed in and connected to the internet |
| Wrong 6-digit code | Wait for a new code and try again |
| No notification on iPhone | Open Peek from the **home-screen icon**, not Safari (needs iOS 16.4+) |
| Mac screenshot or camera fails | Run `./mac-permissions.sh` and allow Peek |
| Still stuck | Ask Claude Code: `Peek isn't working, please check it` |

Never share your password, PIN, authenticator code, ngrok token or screenshot key with anyone.

---

## Update Peek

Your password, settings and history are kept.

- **With Claude Code:** say `update Peek`.
- **By yourself:**
  - Windows: double-click `pause-peek.bat`, run `git pull` in the folder (or download the ZIP again over the old files), then run `setup.bat --no-prompt`.
  - Mac: `git pull`, then `bash resume-peek.sh`, then `bash setup.sh --no-prompt`.
  - Linux: `git pull`, then `bash setup.sh --no-prompt`, then `systemctl --user restart pc-guardian.service`.

---

## For developers

Install the test tools once, then run the tests:

```bash
# Windows
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -q
# Mac / Linux
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q
```

Before every push, run the safety check. It looks for secrets and private files in your new commits, then runs the tests:

```bash
python .claude/hooks/pre_push_check.py
```

**With Claude Code**, this happens by itself. The project's [`.claude/settings.json`](.claude/settings.json) does three things:

- It blocks every `git push` until the safety check passes.
- It checks the JavaScript syntax after every edit to `static/*.js`.
- It stops Claude from reading `config.json`, `data/`, `*.pem` and `guardian.log`.

The rules Claude follows in this project are in [`CLAUDE.md`](CLAUDE.md).
