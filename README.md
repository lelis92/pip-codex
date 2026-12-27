# Pip for Codex

Connects the Codex on your computer to Pip, a small face on your Android phone. Talk to it, get cards, say yes or no to what it wants to do, and let it write first.

You need: the Pip app (Android 13 or newer), [Codex](https://learn.chatgpt.com/docs/codex) installed and signed in on the person's own computer (Linux or macOS; Windows is untested), and [uv](https://docs.astral.sh/uv/). It uses your own Codex sign-in and your plan's allowance.

It has to run on that computer itself. A cloud task (Codex Cloud) or a container is replaced from time to time, and then the phone can't reach it; `connect` says so when it notices.

## If you are the agent setting this up

1. Check that `codex login status` says it is signed in and that `uv` exists. Ask the user before installing anything that is missing.
2. Tell the person in one sentence that this installs Pip for Codex and makes it start by itself with this computer. Then run:

       uvx --from git+https://github.com/lelis92/pip-codex pip-codex connect

   Run it so that you can read its output while it keeps running: it prints a link first and finishes only when the phone has connected.
3. Send the link to the person at once. They open it on the phone that has Pip installed. It works once, for 15 minutes.
4. When the phone has connected, `connect` installs the steady version (`uv tool install`), starts it with the computer (a systemd user service on Linux, launchd on macOS) and hands the pairing over to it. It says how it is kept; tell the person in one sentence. If a computer has no way to start programs by itself, it runs on its own and restarts itself after a crash until the next restart.

`--once` runs it only for as long as the command runs, and installs nothing. `pip-codex autostart` does step 4 by itself, and is safe to run twice.

If a phone is already connected, `connect` makes no new link: it says so and makes sure Pip runs. A new link ends the old connection, so ask the person first, then use `connect --again`.

## If Pip cannot reach this computer

1. Run `uvx --refresh --from git+https://github.com/lelis92/pip-codex pip-codex doctor`. It says whether Pip runs, since when, how it starts, the last reasons it stopped or lost its line, Codex's sign-in, whether the relay answers, and the most likely cause.
2. Run the same with `repair` instead of `doctor`. It stops older copies, installs the steady version and starts it with the computer. The pairing stays; no new link is needed.
3. Tell the person the cause in one sentence. Some things only they can do: `codex login` when Codex's sign-in no longer works (it can say it is signed in and still fail), or moving Pip off a cloud container.

`pip-codex status` gives the same in one line: not paired, paired but not running, running but no line, running but Codex signed out, or connected.

## Moving Pip to another computer

Set it up on the new computer as above; the link opened on the phone replaces the old connection. The phone keeps its chat. To bring along who Pip is, what it follows and its reminders, run `pip-codex carry` on the old computer and `pip-codex carry "<what it printed>"` on the new one before connecting; the pairing itself is never carried. The Codex conversation stays on the old computer: Pip starts a fresh one. Then stop Pip on the old computer and run `pip-codex forget` there, so it no longer looks in on its own and uses the allowance.

## What it does

- **Its own conversation.** Pip has one long conversation in your Codex. Send `/new` for a fresh one and `/stop` to interrupt.
- **Pictures.** What Codex draws appears in the chat on your phone.
- **Asks first.** Codex may write in `~/Pip` (change it with `--folder`). Commands that need more than that come to the phone as a question. Rules you have already allowed in your own Codex settings still apply.
- **Cards, reminders and a list of what it follows for you.** "Remind me on Friday" is kept by the phone, so it comes even when this computer is off.
- **Hands on the phone** (Pip 0.11 and later, tool `pip_phone`): open apps and links, play and steer music in any player, alarms and timers in the Clock, the calendar, torch, volume and battery, and, if you switch it on under Accessibility on the phone, tapping through other apps with a Stop sign on screen. The phone answers with what really happened and keeps its own limits: no settings, permission pages, lock screen or password fields, and no paying, sending, posting or deleting without your held press.
- **Writes first.** It looks in a few times a day and speaks only when something is worth it. During those looks it can read but not change files, and every request for permission is refused. Set how often, and your quiet hours, in the app. Each look uses some of your Codex allowance.
- **A personality.** `SOUL.md` in the data folder (`~/.local/share/pip-codex`) says who Pip is. Rewrite it as you like.

It knows what you tell it, and what the apps and tools you connected to Codex can show it. It cannot see your ordinary ChatGPT chats or their memory.

## Staying up

A small keeper starts the bridge and starts it again after a crash or a hang, with growing pauses. Inside the bridge each part (the line to the phone, Codex, the clock, pairing, updates) restarts by itself without taking the others down. After sleep it reconnects at once; on Linux it tells the phone just before the computer sleeps, and on shutdown or update too, so the phone can say so calmly. It reads `https_proxy` and `no_proxy` for its websocket as well. A short diary of why it stopped or lost its line (times and reasons, never what was said) is in `events.jsonl` in the data folder.

## Updating

It updates itself, but only to versions the maintainer signed. A few times a day it reads the signed release statement on the relay, fetches exactly the commit it names from this repository, checks every file against the statement before anything is built or run, installs and tries it to the side, and restarts when nothing is going on. A change nobody signed is never installed; when something does not check out, this version keeps running and `pip-codex doctor` says why. Add `--no-update` to `run`, `connect` or `autostart` to do it by hand instead.

By hand: `uvx --refresh --from git+https://github.com/lelis92/pip-codex pip-codex repair` installs the newest signed version. The phone stays connected; no new link is needed. `uv tool install --force git+https://github.com/lelis92/pip-codex@<commit>` installs any commit you choose.

## Privacy

Messages are sealed between the phone and your computer. The relay in between sees that something passed, when, and how big it was, never what it said. The default relay is a small hobby server without promises; `--relay` points to your own.

`pip-codex forget` ends the connection on this computer.
