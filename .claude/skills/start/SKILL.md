---
name: start
description: First steps with the UT3 AI Toolkit for a newcomer. Check Python, packages and the UT3 folder, write config.json, draw a first floor plan of a stock map, then suggest prompts to try. Use when someone opens the toolkit for the first time, asks how to begin, or says it does not work yet.
---

# Getting started with the UT3 AI Toolkit

The person may never have used a coding agent, a terminal or Python. Speak plainly, one step at a time, and say
what each command does before you run it. No jargon without a one-line explanation. Keep every reply short.

## 1. Say what this is

In two or three sentences: this toolkit lets an AI agent draw floor plans of any Unreal Tournament 3 map (items,
spawns, flags, Warfare nodes, vehicles, bot paths), answer questions about them, and build new maps from a description.
It needs the person's own UT3 install and only reads it; new maps go to their UT3 documents folder. It can also
film a bot match on a map it built.

## 2. Check the computer

Run `python tools/start.py` and read its output to the person in plain words.

- `python` not found, or the Microsoft Store opens: Python is missing. Install it for them; they should not have to
  type anything. Say what it is and that it is free, ask once for Python and the packages together, then run
  `winget install -e --id Python.Python.3.12 --source winget --scope user --accept-package-agreements --accept-source-agreements`
  (only for this Windows user, no admin rights; the two last options accept the package's terms, so say that too).
  This session does not see the new PATH yet. Don't make them restart now: use the full path
  `%LOCALAPPDATA%\Programs\Python\Python312\python.exe` wherever a guide says `python`, and say at the end that plain
  `python` works once they reopen the agent. If winget is missing or fails, open https://www.python.org/downloads/ with
  them and have them tick "Add python.exe to PATH" in the installer.
- Missing packages: ask, then run `python -m pip install -r requirements.txt`.
- `[found]`: show the path and ask whether it is their UT3, then run the `--game` line it printed.
- `[not found]`: ask where UT3 is installed (the folder with `Binaries` and `UTGame`). Never download the game for
  them and never search their whole disk.

Run the check again until every line says `[ok]`.

## 3. First result in a minute

Run `python tools/atlas/map_atlas.py DM-Deck --paths` (about half a minute, reads only). Show
`output/atlas/DM-Deck/DM-Deck.png` and explain in one sentence what the colours and lines are (floors by height,
items, spawns, the bots' paths). Offer one map they name themselves next.

## 4. Hand over

Offer three or four prompts they can type next, adapted to what worked:

- "/map-atlas Draw WAR-Torlan and explain which nodes connect the two cores."
- "/map-atlas Draw CTF-Coret and CTF-Hydrosis and compare their routes to the flags."
- "/map-atlas Where are the shield belt and the damage amplifier on DM-Deck, and how far apart are they?"
- "/map-atlas Draw every Warfare map and tell me which has the most vehicles."
- "/bot-film Film eight bots on DM-Deck and cut the best 30 seconds." (the game takes the screen for a few minutes)
- "/map-gen Build the example arena and play it with bots." (the UT3 editor and then the game open by themselves)
- "/port-map Bring DM-Antalus from my UT2003 into UT3." (only if they own UT2003 too: `python tools/start.py --ut2003 "<folder>"`)

Point them to START-HERE.md for the full list and the README for the details. Finish with one line on what is now
set up and what is still missing.
