<!-- Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync. -->
# Before a film goes out

Run the three checks on the finished file, after the last cut and the last encode (FFmpeg, `opencv-python`, `numpy`):

```
python tools/flash_check.py FILM.mp4      more than three flashes a second can trigger seizures; names the seconds
python tools/av_sync.py FILM.mp4          does every hit sound when it is seen?
python tools/film_gaps.py FILM.mp4        silence, black or standing pictures nobody planned?
python tools/fit_size.py FILM.mp4 --mb 30      if needed: a copy under a size limit (chat, mail)
```

| Exit code | `flash_check.py` | `av_sync.py` |
|---|---|---|
| 0 | passed | passed; look yourself at moments it lists as not measured |
| 1 | too many flashes, or an error | sound too early or too late, or an error (such as a film without sound) |
| 2 | wrong command line | **not measured, which is not a pass** (or a wrong command line) |

- **Too many flashes:** fewer of them, a smaller or darker area, or a slower fade. Then check again.
- **Not measured:** name some hits yourself (`--at 12.4,30.2`), or give the effects without the music
  (`--audio EFFECTS.wav`, starting with the film). If that fails too, tell the user that the sync is unchecked.
- A film without sound needs no sync check; say so.
- **Gaps:** `film_gaps.py` lists each place with its time and exits with 1 until every one is explained. Look at all of
  them, fix the holes, and name the planned ones (a title card, a dark pause) with `--ok 210-214,247-252`. Read the
  whole list: a list cut off with `head` or `tail` has already hidden a real hole.

## A film with a narrator

```
python tools/subtitles.py SCRIPT.txt FILM.srt --audio VOICE.wav      subtitles, and what the voice says differently
```

It needs `pip install faster-whisper`. The text comes from the script and the times from the spoken words; the places it
lists as heard differently are worth a listen (names are often only misheard).

## Things that looked like mistakes

- **A hard teleport reads as a bad cut** to anyone who doesn't know the game. Cover the jump: cloud, fog, a flash, a
  passing object.
- **Changing the length of one part moves everything timed from the other end.** Music that is timed backwards from the
  finale starts later when the opening grows, and leaves silence. Run `film_gaps.py` again after every change of length.
- **Someone asked a question? Answer it in the picture.** Name the place, show the exact thing they asked about, and only
  then tell the story behind it.

## For films longer than a reel

- **Rehearse small, with sound.** Render the whole film at about 640 pixels with the real sound and settle every cut
  there. The long render only repeats it.
- **Every picture is a pure function of time.** Nothing carries over from frame to frame, no random numbers without a
  seed. Only then can a piece be rendered again, or several at once, without a visible joint.
- **Render in pieces that can restart.** Write each piece under a temporary name and rename it when it is complete;
  after a crash the same command renders only what is missing.
- **Chain long jobs by exit code** (`render && join && check`), never by waiting for a line in a log: when the first job
  dies without a word, the next one waits for hours.
- **Look at dark scenes ten times brighter once.** A glow that is enlarged from a tiny picture leaves faint squares around
  every light, which a good screen shows. Enlarge it with a smooth (B-spline) filter.
- **Keep the pieces in 10 bits** and encode the delivery once, or dark gradients break into bands. Name the colours in
  every encode, or players guess: `-colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv`.
- **Measure before the long render.** Do a few seconds at full size first, with as many pieces at once as you plan, and
  look at the speed and the free memory. Four pieces that fit at 1080p can fill the memory in 4K and crawl.
- **Judge thumbnails at 320 pixels wide.** That is how viewers meet them; YouTube covers the lower right corner with
  the length.
