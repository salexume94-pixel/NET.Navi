"""Windows only: actual installed Piper + Whisper, synthetic public audio, no live mic.

Run only on isolated candidate with existing verified voice models available,
and while no Ella model inference is running. No audio is played or retained.
"""
from pathlib import Path
import json,os,sys,re,threading,time
from ella_voice_reply import PiperPipeSynth,validate_wave

def main():
    result={"synthetic_only":True,"microphone_opened":False,"audio_played":False,
            "piper_ok":False,"output_capability":False,"whisper_ok":False}
    if os.name!="nt":
        result["status"]="Windows only";print(json.dumps(result));return 2
    base=Path(__file__).resolve().parent
    phrase="The blue door is open."
    try:
        start=time.monotonic()
        raw=PiperPipeSynth(base)(phrase,threading.Event(),lambda action:(action() is None))
        pcm,rate=validate_wave(raw)
        result.update(piper_ok=True,piper_seconds=round(time.monotonic()-start,3),audio_seconds=round(len(pcm)/2/rate,3),sample_rate=rate)
    except Exception as exc:
        result["piper_error_class"]=type(exc).__name__
        print(json.dumps(result,sort_keys=True));return 1
    try:
        import sounddevice as sd
        sd.query_devices(kind="output")
        sd.check_output_settings(channels=1,dtype="int16",samplerate=rate)
        result["output_capability"]=True
    except Exception as exc:result["output_error_class"]=type(exc).__name__
    try:
        if not (base/"models/whisper-base.en/model.bin").is_file():raise FileNotFoundError()
        import numpy as np
        from faster_whisper import WhisperModel
        source=np.frombuffer(pcm,dtype="<i2").astype(np.float32)/32768
        count=round(len(source)*16000/rate)
        resampled=np.interp(np.arange(count)*rate/16000,np.arange(len(source)),source).astype(np.float32)
        start=time.monotonic()
        model=WhisperModel(str(base/"models/whisper-base.en"),device="cpu",compute_type="int8",
                           cpu_threads=2,local_files_only=True)
        segments,_=model.transcribe(resampled,language="en",beam_size=3,vad_filter=False,condition_on_previous_text=False)
        text=" ".join(s.text.strip() for s in segments).strip()
        result.update(whisper_seconds=round(time.monotonic()-start,3),transcript=text,
                      whisper_ok="the blue door is open" in " ".join(re.findall(r"[a-z]+",text.casefold())))
    except Exception as exc:result["whisper_error_class"]=type(exc).__name__
    print(json.dumps(result,sort_keys=True))
    return 0 if all(result[k] for k in ("piper_ok","output_capability","whisper_ok")) else 1
if __name__=="__main__":
    raise SystemExit(main())
