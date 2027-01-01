---
name: bot-film
description: 'Film a bot match on a UT3 map with the UT3 AI Toolkit - a director mutator follows the bots on foot and in vehicles and cuts to whoever is fighting or carrying the flag, ffmpeg records the game window with the game sound, and a picker cuts the best moments of several takes into a highlight reel. Use when the user wants gameplay footage, a trailer clip or a highlight reel of a UT3 map (stock or generated), or asks to "film the bots".'
---

# Bot film (UT3 AI Toolkit)

Three tools in `tools/mapgen/`, one chain: **director** (the ForgeCam mutator) -> **recorder** (`Film-Map.ps1`) ->
**picker** (`film_pick.py`). Read `CLAUDE.md` first. Talk to the user in plain words.

Needs: ffmpeg 8 or newer on PATH; for the reel `python -m pip install opencv-python numpy`, for the game's sound also
`soundcard`. Ask before installing. The UT3 install stays untouched; the mutator goes to the user's UT3 documents folder.

## Steps

1. **Camera, once** (and again after every toolkit update): close UT3, run `.\tools\mapgen\Build-ForgeCam.ps1`.
2. **Record takes.** Tell the user first: the game's window takes the screen and closes by itself, the screen must stay
   unlocked and the window not minimized.
   `.\tools\mapgen\Film-Map.ps1 -Map DM-Deck -Seconds 120 -Bots 8 -Skill 7`
   - The game type goes with the map: CTF `-Game UTGameContent.UTCTFGame_Content`, Vehicle CTF
     `-Game UTGameContent.UTVehicleCTFGame_Content`; deathmatch is the default. Warfare is untested.
   - `-Sound` records the game's sound too (see Traps). `-Dist 300` moves the camera further back.
   - Two or three takes of two minutes give the picker a real choice.
   Output in `output\mapgen\film\<Map>\`: `take-<time>.mp4` and `.cuts.txt`, the log of the director: `ForgeFilm rate`
   (game seconds per real second), `ForgeFilm cut <seconds> <bot>`, `ForgeFilm kill <seconds> <killer|victim|off>
   <killer> > <victim>`. The third word says whether the bot on camera made the kill, died, or it happened elsewhere.
3. **Check the takes**: make a contact sheet (`ffmpeg -i take.mp4 -vf "fps=1/4,scale=384:-1,tile=5x6" -frames:v 1
   sheet.png`) and look at it. The first six seconds are a still view before the director starts; the picker skips them.
4. **Reel.** `python tools\mapgen\film_pick.py reel.mp4 take1.mp4 take2.mp4 --seconds 60`
   Writes the reel (1920x1080, 60 fps), `reel_sheet.png` (middle of every clip) and `reel.clips.json` (where each clip
   comes from). Look at the sheet. Kills on camera raise a clip's score (`--kill 0.6`; 0 = by the picture only).
5. **Before a film goes out** (a reel, or anything cut from it), check the finished file:
   `python tools\flash_check.py reel.mp4` (too many flashes can trigger seizures) and, if it has sound,
   `python tools\av_sync.py reel.mp4`. Exit code 1 = fix it first; 2 from `av_sync.py` = **not measured, not passed**.
   `python tools\frame_check.py reel.mp4 --sheet odd.jpg` shows faults that last only one to three pictures; with subtitles,
   `python tools\subtitle_preview.py reel.mp4 reel.srt` shows what they cover.
   What to do then, and tips for longer films: `docs/FINISH-A-FILM.md`.

## The director

Every 4.5 to 7.5 seconds it scores the bots (sees an enemy, the closer the better; carries a flag; waiting bots and
the one just shown count less) and cuts to the best one. A fallen bot stays in the picture for a second. The camera
hangs behind the bot, looks towards its enemy and keeps clear of walls; behind a vehicle it stays further back.

## Traps

- "log: ... not certain" from the picker means that it could not line the log up with the video: it then uses the cuts it
  sees and ignores the kills. Dark maps and takes under a minute are the usual reason.
- **Sound** is a recording of the speakers after their volume setting. Muted or very low speakers give a silent take (the
  script warns). Ask the user before you change the volume, and say that everything the PC plays lands in the take:
  mute notifications. The map's music is off in a bot match, because cut music sounds broken in a reel; `-Music` keeps it.
- UT3's game time runs 1.1 times as fast as real time. The log says so, and the picker uses it.
- **Slow PC**: `-Speed 0.5` runs the game at half speed while it is recorded, so fewer pictures are missed. The picker
  handles such takes, but the reel is then slow motion. Full speed again:
  `ffmpeg -i take.mp4 -vf "setpts=0.5*PTS,fps=60" -an fast.mp4`.
- An MP4 is written only after its length, size, sound and decoding were checked. When something was odd, the raw
  MKV (and WAV) stays next to it; `Complete-Take.ps1` finishes it by hand.
- The compiler names the failing line as `ForgeKills.uc(14) : Error, ...`. `Attach` and other names of the engine's own
  functions cannot be used for new functions with other parameters.
