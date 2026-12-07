---
name: onboarding
description: Install and set up Second Brain on this Mac for someone who may not be technical. Use when the user says "run the Second Brain onboarding", "set up Second Brain", "install Second Brain", or "onboard me to Second Brain".
---

# Second Brain onboarding

You are setting up Second Brain for someone who may never have used a terminal. Work in plain words. Do every step you can yourself; only ask the user to do something when it needs them (a password, a browser sign-in, a choice). Before each step, say in one short sentence what you are about to do and why. Never ask them to edit a file.

## 1. Check the Mac

Run these checks yourself and fix what's missing:

- **macOS:** `uname -s` must print `Darwin`. If it doesn't, stop and explain that Second Brain runs on a Mac only.
- **Homebrew:** `command -v brew`. If it's missing, the installer needs their Mac password, so ask them to run it themselves by typing this into the Claude prompt (the `!` runs it here):
  `! /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`
  Then tell them to follow its prompts and say "done".
- **Python:** `test -x /opt/homebrew/bin/python3 || brew install python`
- **GitHub CLI:** `command -v gh || brew install gh`. Then `gh auth status`. If they aren't signed in, ask them to run `! gh auth login`, pick GitHub.com, HTTPS and "Login with a web browser", and say "done" when the browser says they're signed in.

## 2. Download Second Brain

Find where this plugin came from: run `claude plugin marketplace list` and take the GitHub `owner/repo` listed for the `second-brain` marketplace.

- If `~/second-brain` doesn't exist: `gh repo clone <owner/repo> ~/second-brain`
- If it exists: `git -C ~/second-brain pull --ff-only`

Every later command must use absolute paths under `~/second-brain`, or `cd ~/second-brain &&` in the same command: the working directory resets between commands.

## 3. Run the setup

Read `~/second-brain/.claude/skills/onboard/SKILL.md` and follow it step by step, from here, without asking the user to restart. Keep using plain words. In particular:

- **Connectors:** when it's time to connect Slack, Google Drive, Calendar and the rest, open the app's Connectors page for them (`open http://127.0.0.1:7878`, or the port in `~/second-brain/state/app.port`). For any connector marked Not connected, tell them to click **Connect** next to it, sign in in the browser, then come back and click **Check status**. Then click **Add** together.
- **Schedules:** the setup asks the owner to install the schedules themselves. Give them the exact line to type: `! ~/second-brain/bin/install-schedules.sh`
- **Company extension:** after the first area is created, run `/opt/homebrew/bin/python3 ~/second-brain/bin/extensions.py`. It checks, through their own GitHub access, whether their company shares an extension (for example a decision ledger) and adds it. If it finds none, say so in one line and move on.

## 4. Finish

Tell them, in three short lines:

1. Their queue is at the app address above; bookmark it.
2. Next time, open Second Brain's own commands by starting Claude in its folder: `cd ~/second-brain && claude`.
3. Nothing is ever sent, posted or merged until they press the button on that exact step.
