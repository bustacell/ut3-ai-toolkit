# UT3 AI Toolkit: instructions for coding agents (Codex and others)

This file is the entry point for agents that read `AGENTS.md` (OpenAI Codex and others). The project rules are
maintained in one place for every agent: **read [CLAUDE.md](CLAUDE.md) first and follow it.** Everything in it applies
to you, not only to Claude Code: where it says "Claude", read "you".

The most important rules, in short (CLAUDE.md has the full list and the reasons):
- The map atlas only reads game files. Never change stock files or the game's INI files. Generated maps go to the
  user's UT3 documents folder, not into the install.
- Never commit game content, rendered floor plans of stock maps or personal data. Enable the privacy hook once per
  clone: `git config core.hooksPath .githooks`. Never bypass it.
- Ask the user before every download or install, and before changing anything outside the toolkit and game folders.
- Nothing is published or uploaded unless the user asks.

Workflows (skills). Each Codex skill in `.agents/skills/` points to the shared workflow in `.claude/skills/`, so both
agents follow the same steps. In Codex, start one with `$name`; in Claude Code with `/name`.
- **`$map-atlas`**: `.agents/skills/map-atlas/SKILL.md` points to `.claude/skills/map-atlas/SKILL.md`.
- **`$map-gen`**: `.agents/skills/map-gen/SKILL.md` points to `.claude/skills/map-gen/SKILL.md`.
- **`$port-map`**: `.agents/skills/port-map/SKILL.md` points to `.claude/skills/port-map/SKILL.md`.
- **`$bot-film`**: `.agents/skills/bot-film/SKILL.md` points to `.claude/skills/bot-film/SKILL.md`.
- **`$start`**: `.agents/skills/start/SKILL.md` points to `.claude/skills/start/SKILL.md`.

New here? Run `$start`: it checks Python, the packages and the game folder (`python tools/start.py`), draws a first
floor plan and suggests what to try next. Keep `.agents/skills` and `.claude/skills` in sync when you add a skill.
