"""Simulator backend probe, not proof of audible speaker output.

Place representative WAV and MP3 files in audio/test.wav and audio/test.mp3
beside this module. Package both OpenAL and FFmpeg plugin dylib names.
"""

import os
import struct
import sys
import time

from panda3d.core import AudioManager, AudioSound, Filename, MovieAudio, loadPrcFileData

assert sys.platform == "ios"
root = os.path.join(os.path.dirname(__file__), "audio")
frameworks = os.path.abspath(os.path.join(root, "..", "..", "..", "Frameworks"))
loadPrcFileData(
    "",
    f"audio-library-name p3openal_audio\nload-audio-type mp3 p3ffmpeg\n"
    f"plugin-path {frameworks}\nnotify-level-audio debug",
)


def path(name):
    return Filename.fromOsSpecific(os.path.join(root, name))


required = {"test.wav", "test.mp3"}
names = required | {name for name in os.listdir(root) if name.lower().endswith(".wav")}
for name in sorted(names):
    movie = MovieAudio.get(path(name))
    cursor = movie.open() if movie else None
    assert cursor and 0 < cursor.length() <= 30, name
    raw = bytes(cursor.readSamples(int(min(2, cursor.length()) * cursor.audioRate())))
    samples = [value for (value,) in struct.iter_unpack("<h", raw)]
    peak = max(abs(value) for value in samples)
    assert peak > 0, name
    print(
        "AUDIO_DECODED_PCM", name, cursor.length(), cursor.audioRate(),
        cursor.audioChannels(), len(samples), peak, flush=True,
    )

manager = AudioManager.createAudioManager()
assert manager.isValid() and "OpenALAudioManager" in str(manager), str(manager)
print("AUDIO_OPENAL_BACKEND_READY", flush=True)
for mode in (AudioManager.SM_sample, AudioManager.SM_stream):
    for name in ("test.wav", "test.mp3"):
        sound = manager.getSound(path(name), False, mode)
        assert 0 < sound.length() <= 30, name
        sound.setLoop(False)
        sound.play()
        observed_playing = False
        deadline = time.monotonic() + sound.length() + 3
        next_report = 0
        while time.monotonic() < deadline:
            manager.update()
            observed_playing |= sound.status() == AudioSound.PLAYING
            if time.monotonic() >= next_report:
                print("AUDIO_PROGRESS", name, mode, sound.getTime(), sound.status(), flush=True)
                next_report = time.monotonic() + 1
            if observed_playing and sound.status() != AudioSound.PLAYING:
                break
            time.sleep(0.02)
        assert observed_playing and sound.status() != AudioSound.PLAYING, (name, mode)
        print("AUDIO_BACKEND_COMPLETED", name, mode, flush=True)
manager.shutdown()
print("PANDA_IOS_AUDIO_BACKEND_PROBE_COMPLETE", flush=True)
