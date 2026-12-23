# Start here

New to AI coding agents? This page takes you from nothing to your first UT3 floor plan in about 15 minutes. You type
what you want in plain English; the agent runs the tools.

## What you need

- A Windows 10 or 11 PC with **your own install of Unreal Tournament 3**.
- An AI coding agent: **Claude Code** (needs a paid Claude plan or an API account) or **Codex** (OpenAI). The
  steps below use Claude Code; Codex works the same way.

The toolkit only reads your install. Everything it draws goes into its own `output` folder; maps it builds go to your
UT3 documents folder.

## 1. Get the toolkit

Download the ZIP from the [latest release](../../releases/latest) and unzip it to a short path without spaces, for
example `C:\UT3Toolkit`.

## 2. Install Claude Code

Get the Claude desktop app and use its **Code** tab, or install the command-line version: open **PowerShell**
(press Start, type `powershell`, press Enter) and run:

```powershell
irm https://claude.ai/install.ps1 | iex
```

Sign in when it asks. The [Claude Code page](https://claude.com/claude-code) has the details.

Using **Codex** instead? Install it as OpenAI describes and open the toolkit folder in it; it reads `AGENTS.md`
and the skills in `.agents/skills/`.

## 3. Open the toolkit and type /start

In the desktop app, pick the toolkit folder as the project. On the command line:

```powershell
cd C:\UT3Toolkit
claude
```

Then type:

```
/start
```

The agent checks your PC, installs Python and its packages if they are missing, finds your UT3 folder (or asks you for it) and draws a floor plan of
DM-Deck with its items, spawns and bot paths. It asks before it installs anything.
In Codex, type `$start` instead.

## 4. Try more

Some prompts to copy:

- `/map-atlas Draw WAR-Torlan and explain which nodes connect the two cores.`
- `/map-atlas Draw CTF-Coret and CTF-Hydrosis and compare their routes to the flags.`
- `/map-atlas Where are the shield belt and the damage amplifier on DM-Deck, and how far apart are they?`
- `/map-atlas Draw every Warfare map and tell me which has the most vehicles.`
- `/map-gen Build the example arena and play it with bots.`
- `/map-gen Make a small deathmatch map with a pit in the middle and the shield belt at the bottom.`
- `/port-map Bring DM-Antalus from my UT2003 into UT3 and play it with bots.` (needs your own UT2003 as well)
- `/bot-film Film eight Godlike bots on DM-Deck and cut the best 30 seconds.`
- `Something went wrong. Read the last error and fix it.`

Your own maps work too, as long as their `.ut3` file lies somewhere under `UTGame\CookedPC`.

## Without an agent

Every step also runs by hand. Install Python first (`winget install Python.Python.3.12` in PowerShell, then open a new
PowerShell window). `python tools/start.py` checks your setup and prints the next commands. The
[README](README.md) lists them all.

## When something goes wrong

| Problem | Fix |
| --- | --- |
| `python` opens the Microsoft Store or is "not recognized" | Type `/start`: the agent installs Python for you. Just installed? Close and reopen the agent or PowerShell once. |
| "does not look like a UT3 folder" | Give the folder that contains `Binaries` and `UTGame`, not one of those two. |
| Drawing all maps makes the PC slow | Ask for fewer at a time (`--jobs 4`). |
| The agent did something you did not want | Say so. It is your PC: ask it to undo, or to explain first and wait. |

## Words you will see

- **Agent**: an AI that can read files and run commands on your PC, with your permission.
- **Skill**: a written recipe the agent follows, started with `/name` (`/start`, `/map-atlas`, `/map-gen`, `/bot-film`), or `$name` in Codex.
- **Path nodes**: the invisible points bots walk between. `--paths` draws them.
- **config.json**: your local settings (where UT3 is installed). It stays on your PC.
