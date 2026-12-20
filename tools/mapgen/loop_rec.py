# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Record what the speakers play (WASAPI loopback) until a stop file appears. Used by Film-Map.ps1 -Sound.

    python tools/mapgen/loop_rec.py out.wav stopfile

Writes out.wav (48 kHz stereo, 16 bit) and out.wav.json with the wall-clock time (epoch seconds) of the first
sample, so the sound can be lined up with a video recorded with wall-clock timestamps. Everything the computer
plays is recorded: mute notifications and other programs while a take runs. Needs `pip install soundcard`.
"""
import json
import os
import sys
import time
import wave

import numpy as np
import soundcard as sc

RATE, BLOCK = 48000, 4800


def main():
    out, stop = sys.argv[1], sys.argv[2]
    mic = sc.get_microphone(id=sc.default_speaker().id, include_loopback=True)  # by id: a headset mic can share the name
    chunks = []
    with mic.recorder(samplerate=RATE, channels=2, blocksize=BLOCK) as rec:
        first = rec.record(numframes=BLOCK)
        t0 = time.time() - BLOCK / RATE
        chunks.append(first)
        while not os.path.exists(stop):
            chunks.append(rec.record(numframes=BLOCK))
    data = np.clip(np.concatenate(chunks), -1, 1)
    with wave.open(out, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((data * 32767).astype('<i2').tobytes())
    with open(out + '.json', 'w') as fh:
        json.dump({'start_epoch': t0, 'seconds': len(data) / RATE}, fh)


if __name__ == '__main__':
    main()
