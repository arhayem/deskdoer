# Deskdoer

**Lets AI use your Mac, only as far as you allow.**

Deskdoer is a Mac menu bar app and local MCP server. It lets AI apps such as Claude Desktop, Claude Code, Cursor and VS Code use your calendar, mail, notes, files and more.

**It asks before anything changes.** By default an AI app can look things up, but adding, changing, moving or opening a web page brings up a question first, and no answer means no.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/panel-dark.png">
  <img src="docs/panel-light.png" alt="The Deskdoer panel: the safety setting, the apps AI apps can use, the connected AI apps, and what they did last" width="372">
</picture>

## What it does

| App | What an AI app can do |
|---|---|
| **Mail** | Find and read emails, file and flag them, save attachments, write drafts. It can't send |
| **Calendar, Reminders** | Look, add, change and delete |
| **Contacts** | Look up, change and delete |
| **Notes** | Search, read and write |
| **Files** | List, search, read and save files, and move them to the Bin |
| **Documents** | Read PDF, Word, Excel and PowerPoint; create Word and Excel files |
| **Screenshots and time** | Take a picture of the screen; tell the time |
| **Weather** | The forecast for a town |
| **Messages** (off at first) | Read your texts. Sending is a separate choice |
| **Web browser** (off at first) | Use web pages in its own browser, separate from yours |
| **Shortcuts, Music** (off at first) | Run your shortcuts; control Music |
| **Obsidian** | Search, read and write notes, if you have it |

Under **Settings → Show unfinished apps** there are also Stocks, Zoom recordings, Todoist and OmniFocus.

## How it stays safe

You choose what happens when an AI app wants to change something:

- **Read only:** nothing can be changed. Opening a web page still asks you.
- **Ask first** (the default): you're asked before each change and before each web page. You can allow one app, or one website, for 15 minutes.
- **Allow:** everything goes ahead.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/question-dark.png">
  <img src="docs/question-light.png" alt="A question: Claude Desktop wants to move Budget.xlsx to the Bin, with the buttons Don't allow and Allow once" width="283">
</picture>

Whatever you choose:

- **Deleting, sending a text and running a shortcut** are asked about every time in Ask first. Files only ever go to the Bin.
- **Out of reach:** hidden files, your Library folder (iCloud Drive and other cloud folders are fine), system files, and Deskdoer's own settings and code.
- **Web pages are asked about by website,** because an address can carry information out. The question shows the site's real name first, then the whole address.
- **It never types passwords.** To sign in to a website, you type into a window it opens, and AI apps are kept out of that window until you say you've finished.
- **Only programs on this Mac with the access key can connect.** It listens on 127.0.0.1 only.
- **Records hold names only.** The activity list and technical log keep the tool, the AI app, the time and a word for the outcome. They never hold what was asked, what was found, file names or error messages.
- **No account, and nothing is collected.** Mail, web pages, Todoist, weather ([Open-Meteo](https://open-meteo.com)) and stocks (Yahoo) go straight to those services. Checking for a new version asks GitHub, only when you choose it.

## Install it

You need macOS 14 or later, Apple's Command Line Tools (`xcode-select --install`) and [uv](https://docs.astral.sh/uv/getting-started/installation/) (`brew install uv`). The script checks for these first and tells you what is missing.

```sh
git clone https://github.com/arhayem/deskdoer.git
cd deskdoer
scripts/install.sh                 # add --login-item to open it at every login
```

It gets its own Python and libraries, puts the app in your Applications folder in your home folder, and opens it. You can delete the downloaded folder afterwards. To update, download the new version and run the script again: your settings stay, and so do macOS permissions unless the app itself changed.

The first time, three short steps take you through connecting an AI app, choosing what it can use, and asking it something.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/first-run-dark.png">
  <img src="docs/first-run-light.png" alt="The panel the first time, with three steps to start" width="372">
</picture>

<sub>Everything in these pictures is made up.</sub>

## Connect your AI app

Click the menu bar icon, then **Connect** next to the app:

- **Claude Desktop:** quit it and open it again. It needs [Node.js](https://nodejs.org) to reach Deskdoer.
- **Claude Code:** new sessions can use it straight away. In an open one, type `/mcp`.
- **Cursor, VS Code:** restart the app.

For any other app that supports MCP over HTTP, choose **Connect another app by hand**. That copies the address and access key. Keep the key private: it lets a program use Deskdoer.

Connecting adds Deskdoer to that app's settings and keeps a copy of the old settings next to them, without the access key.

## macOS permissions

An app that still needs something says so in amber, with a button that takes you there.

| For | Permission |
|---|---|
| Calendar, Reminders, Contacts | macOS asks when you press **Allow** |
| Notes, Music, OmniFocus | Automation, asked the first time an AI app uses them |
| Messages | Full Disk Access, switched on by hand |
| Screenshots | Screen Recording, switched on by hand (see below) |

**To allow screenshots:**

1. Open **System Settings → Privacy & Security → Screen & System Audio Recording**.
2. If Deskdoer isn't in the list, click **+**, press **Cmd+Shift+G**, paste `~/Applications/Deskdoer.app` and click **Open**. It's in the Applications folder inside your home folder, not the one in the Finder sidebar.
3. Switch Deskdoer on, and choose **Quit & Reopen** if macOS asks.

**Mail** needs an app-specific password from your mail provider, kept in your login keychain. For Proton, use Proton Mail Bridge. **Web browser** downloads its own browser (about 150 MB).

## Limits

- An AI app can read whatever you leave switched on, and what it reads goes to the company behind it. Switch off what you don't want it to see.
- Text in an email or on a web page can try to trick an AI app. The questions are there for that, so read them, and be careful with **Allow** and the 15-minute choices.
- If you allow a website for 15 minutes, that site receives whatever the AI app opens or types there. **Run its own code** on a page is asked about separately, because such code can contact any site.
- When Claude Code is connected, its own command-line tool is given the access key, so other programs on your Mac could see the key for a moment.
- Deskdoer controls what goes through Deskdoer. A program that already runs as you, including an AI app you let run any command in Terminal, can go around it: it could read Deskdoer's settings and access key, and the mail password or Todoist token saved in your keychain. Use an app-specific password, which you can cancel at any time, and be careful which commands you allow.
- Questions close after 2 minutes, so anything running while you're away can't make changes in Ask first.
- The app isn't checked by Apple, which is why you build it on your own Mac.

## Remove it

Choose **Settings → Remove Deskdoer**, or run:

```sh
scripts/uninstall.sh                 # add --everything to remove settings, passwords and the activity list too
```

Your AI apps are disconnected and the rest goes to the Bin. The browser download stays in `~/Library/Caches/ms-playwright`, because other tools may share it.

## How it works

macOS gives permissions to an app, not to a script. So a tiny app (`app/launcher.c`) starts the Python program, which draws the panel and runs a local [MCP](https://modelcontextprotocol.io) server on port 3418. To use another port, set `http_port` in `~/.config/deskdoer/config.json`, then connect your AI apps again.

- `server.py`: the rules, checked on every call, and the question before a change.
- `services.py`: the apps, the settings, and which tools only look. A new tool counts as a change until it is listed there.
- `common.py`: which files are out of reach, and passwords.
- `readiness.py`: what each app still needs.
- `menubar.py`, `ui.py`, `phrases.py`: the panel and its wording.
- `activity.py`, `safelog.py`: the records.
- One file for each app, such as `mail.py` and `webauto.py`.

To work on it:

```sh
scripts/install.sh --dev                              # run straight from this folder; restart it after a change
uv run python -m unittest discover tests              # uses a made-up home folder, never your files
uv run python scripts/make-pictures.py                # draws the pictures above
.venv/bin/deskdoer-server                            # the same tools over stdio, without the app or its questions
```

Run without the app, it can't ask you, so in Ask first every change is refused.

macOS forgets permissions when the app's signature changes. To keep them while changing `app/`, set `SIGN_ID` to the name of a code-signing certificate in your keychain.

## Licence

[MIT](LICENSE)
