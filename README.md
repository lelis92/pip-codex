# Pip for Codex

Connects the Codex on your computer to Pip, a small face on your Android phone. Talk to it, get cards, say yes or no to what it wants to do, and let it write first.

You need: the Pip app (Android 13 or newer), [Codex](https://learn.chatgpt.com/docs/codex) installed and signed in on Linux or macOS, and [uv](https://docs.astral.sh/uv/). It uses your own Codex sign-in and your plan's allowance.

## If you are the agent setting this up

1. Check that `codex login status` says it is signed in and that `uv` exists. Ask the user before installing anything that is missing.
2. Run this **in the background** and leave it running:

       uvx --from git+https://github.com/lelis92/pip-codex pip-codex connect

3. It prints a link. Send it to the user at once. They open it on the phone that has Pip installed. It works once, for 15 minutes.
4. When they are connected, offer to make it permanent, so Pip also works after a restart. Stop the command from step 2 first, then:

       uv tool install git+https://github.com/lelis92/pip-codex
       pip-codex autostart

## What it does

- **Its own conversation.** Pip has one long conversation in your Codex. Send `/new` for a fresh one and `/stop` to interrupt.
- **Pictures.** What Codex draws appears in the chat on your phone.
- **Asks first.** Codex may write in `~/Pip` (change it with `--folder`). Commands that need more than that come to the phone as a question. Rules you have already allowed in your own Codex settings still apply.
- **Cards, reminders and a list of what it follows for you.** "Remind me on Friday" is kept by the phone, so it comes even when this computer is off.
- **Hands on the phone** (Pip 0.11 and later, tool `pip_phone`): open apps and links, play and steer music in any player, alarms and timers in the Clock, the calendar, torch, volume and battery, and, if you switch it on under Accessibility on the phone, tapping through other apps with a Stop sign on screen. The phone answers with what really happened and keeps its own limits: no settings, permission pages, lock screen or password fields, and no paying, sending, posting or deleting without your held press.
- **Writes first.** It looks in a few times a day and speaks only when something is worth it. During those looks it can read but not change files, and every request for permission is refused. Set how often, and your quiet hours, in the app. Each look uses some of your Codex allowance.
- **A personality.** `SOUL.md` in the data folder (`~/.local/share/pip-codex`) says who Pip is. Rewrite it as you like.

It knows what you tell it, and what the apps and tools you connected to Codex can show it. It cannot see your ordinary ChatGPT chats or their memory.

## Updating

It updates itself: a few times a day it asks the relay for the newest version number, fetches it from this repository, checks that it starts, and restarts when nothing is going on. That means it runs new code from here without asking. Add `--no-update` to `run`, `connect` or `autostart` to do it by hand instead.

By hand, or from a version before 0.3.0:

If it was installed for good: `uv tool upgrade pip-codex`, then restart it. On Linux: `systemctl --user restart pip-codex`. On macOS: `launchctl kickstart -k gui/$(id -u)/dev.pip.codex`.

If it runs with `uvx`: stop that one process, then start `uvx --refresh --from git+https://github.com/lelis92/pip-codex pip-codex run` in the background. The phone stays connected; no new link is needed.

## Privacy

Messages are sealed between the phone and your computer. The relay in between sees that something passed, when, and how big it was, never what it said. The default relay is a small hobby server without promises; `--relay` points to your own.

`pip-codex status` shows the connection and `pip-codex forget` ends it.
