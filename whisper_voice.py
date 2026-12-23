"""Optional CPU-only microphone transcription; audio stays in memory."""
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from pathlib import Path
import time

MODEL = Path(__file__).resolve().parent / "models" / "whisper-base.en"
_model = None

def listen(cancel=None):
    cancelled=cancel or (lambda:False)
    if cancelled():return ""
    global _model
    if _model is None:
        _model = WhisperModel(str(MODEL), device="cpu", compute_type="int8",
                              cpu_threads=2, local_files_only=True)
    if cancelled():return ""
    chunks = []
    started = False
    last_voice = time.monotonic()
    begin = last_voice
    with sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=1600) as stream:
        while not cancelled() and time.monotonic() - begin < 30:
            block, overflow = stream.read(1600)
            now = time.monotonic()
            loud = float(np.sqrt(np.mean(block ** 2))) > 0.004
            if loud:
                started = True
                last_voice = now
            chunks.append(block.copy())
            if not started:
                chunks = chunks[-5:]
                if now - begin > 8:
                    return ""
            elif now - last_voice > 1.3:
                break
    if cancelled() or not started:
        return ""
    audio = np.concatenate(chunks).reshape(-1)
    segments, _ = _model.transcribe(audio, language="en", beam_size=3,
                                    vad_filter=True, condition_on_previous_text=False)
    words=[]
    for segment in segments:
        if cancelled():return ""
        words.append(segment.text.strip())
    return "" if cancelled() else " ".join(words).strip()
