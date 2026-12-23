"""Synthetic local voice tests: no actual mic/speaker/Piper/model/Windows."""
import io
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import wave
from unittest.mock import patch
from ella_voice_reply import (VoiceReplyController, VoiceReplyError, VoiceUnavailable,
                              VoiceCancelled, PiperPipeSynth, MemoryPlayback, validate_wave)
from ella_voice_synth_child import synthesize

def fixture_wave(frames=1600):
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
        w.writeframes(b"\x00\x00"*frames)
    return out.getvalue()

class Revision:
    def __init__(self):
        self.active=True
        self.lock=threading.Lock()
        self.calls=0
    def __call__(self,callback):
        with self.lock:
            self.calls+=1
            if not self.active:return False
            callback();return True
    def invalidate(self):
        with self.lock:self.active=False

def wait(predicate,timeout=2):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.005)
    raise AssertionError("Voice fixture did not complete")

class Tests(unittest.TestCase):
    def test_model_api_writes_only_in_memory(self):
        calls=[]
        class Voice:
            def synthesize_wav(self,text,w):
                calls.append(text)
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
                w.writeframes(b"\x00\x00"*160)
        def factory(model,**kw):
            calls.append((model,kw))
            return Voice()
        wav=synthesize("Dummy test reply.",Path("fixture.onnx"),Path("fixture.onnx.json"),factory)
        self.assertEqual(validate_wave(wav), (b"\x00\x00"*160,16000))
        self.assertEqual(calls[0][1],{"config_path":"fixture.onnx.json","use_cuda":False})
        self.assertEqual(calls[1],"Dummy test reply.")
        with self.assertRaises(RuntimeError):
            synthesize("Dummy test reply.",Path("fixture.onnx"),Path("fixture.onnx.json"),lambda *a,**k:object())

    def test_worker_serial_and_no_sensitive_payload(self):
        started=threading.Event();release=threading.Event();synth_calls=[];played=[]
        def synth(t,c,g):
            synth_calls.append(t);started.set()
            while not release.wait(.005):
                if c.is_set():raise VoiceCancelled()
            return fixture_wave()
        def play(d,c,g):
            if not g(lambda:played.append(d)):raise VoiceCancelled()
        c=VoiceReplyController(synth=synth,playback=play)
        self.addCleanup(lambda:(c.close(),wait(lambda:c.is_closed)))
        self.assertEqual(synth_calls,[])
        with self.assertRaises(VoiceReplyError):c.submit("My password is dummy.",permit=Revision())
        with self.assertRaises(VoiceReplyError):c.submit("x"*4097,permit=Revision())
        rid=c.submit("Safe dummy reply.",permit=Revision(),request_id=17)
        self.assertEqual(rid,17);self.assertTrue(started.wait(1))
        with self.assertRaises(VoiceReplyError):c.submit("Second safe reply.",permit=Revision())
        release.set();wait(lambda:not c.busy)
        events=c.poll()
        self.assertEqual([e.kind for e in events],["started","complete"])
        self.assertTrue(all(e.request_id==17 for e in events))
        self.assertEqual(len(played),1)
        self.assertNotIn("Safe dummy reply",repr(events))

    def test_revision_invalidated_during_synthesis_never_plays(self):
        start=threading.Event();release=threading.Event();played=[]
        def synth(t,c,g):
            start.set();release.wait(1);return fixture_wave()
        c=VoiceReplyController(synth=synth,playback=lambda *a:played.append(True))
        self.addCleanup(lambda:(c.close(),wait(lambda:c.is_closed)))
        revision=Revision();c.submit("Dummy remembered fact.",permit=revision)
        self.assertTrue(start.wait(1));revision.invalidate();release.set()
        wait(lambda:not c.busy)
        self.assertEqual(played,[])
        self.assertEqual([e.kind for e in c.poll()],["started","cancelled"])

    def test_cancel_while_synthesizing_discards_and_close_stops_worker(self):
        start=threading.Event();played=[]
        def synth(t,c,g):
            start.set()
            if c.wait(1):raise VoiceCancelled()
            return fixture_wave()
        c=VoiceReplyController(synth=synth,playback=lambda *a:played.append(True))
        c.submit("Dummy.",permit=Revision());self.assertTrue(start.wait(1))
        c.close();wait(lambda:c.is_closed)
        self.assertEqual(played,[])
        self.assertEqual([e.kind for e in c.poll()],["started","cancelled"])
        with self.assertRaises(VoiceReplyError):c.submit("Dummy.",permit=Revision())

    def test_permit_denied_before_synthesis(self):
        played=[];rev=Revision();rev.invalidate()
        c=VoiceReplyController(synth=lambda *a:played.append(True),playback=lambda *a:played.append(True))
        self.addCleanup(lambda:(c.close(),wait(lambda:c.is_closed)))
        c.submit("Dummy.",permit=rev);wait(lambda:not c.busy)
        self.assertEqual(played,[])
        self.assertEqual([e.kind for e in c.poll()],["cancelled"])

    def test_playback_stops_on_rev_invalidation_without_disk(self):
        rev=Revision();started=[]
        class Stream:
            def start(self):started.append("start")
            def write(self,pcm):
                started.append("write")
                rev.invalidate()
            def stop(self):started.append("stop")
            def abort(self):started.append("abort")
            def close(self):started.append("close")
        with self.assertRaises(VoiceCancelled):
            MemoryPlayback(lambda **k:Stream())(fixture_wave(),threading.Event(),rev)
        self.assertEqual(started,["start","write","abort","close"])

    def test_playback_normal_completes_and_rejects_invalid_wave(self):
        calls=[]
        class Stream:
            def start(self):calls.append("start")
            def write(self,pcm):calls.append(len(pcm))
            def stop(self):calls.append("stop")
            def abort(self):calls.append("abort")
            def close(self):calls.append("close")
        p=MemoryPlayback(lambda **k:Stream())
        p(fixture_wave(),threading.Event(),Revision())
        self.assertEqual(calls[0],"start")
        self.assertEqual(calls[-2:],["stop","close"])
        self.assertEqual(sum(x for x in calls if isinstance(x,int)),3200)
        with self.assertRaises(VoiceUnavailable):p(b"not a WAV",threading.Event(),Revision())

    def test_owned_anonymous_pipe_fixture_receives_exact_text_and_cleans(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"ella_voice_synth_child.py").write_text("# fixture never executed\n")
            d=root/"models"/"piper";d.mkdir(parents=True)
            for name in ("en_US-amy-medium.onnx","en_US-amy-medium.onnx.json"):(d/name).write_bytes(b"FIXTURE")
            events=[];text_bag=[];done=threading.Event()
            class Process:
                def __init__(self,r,w):
                    self.thread=threading.Thread(target=self.fake,args=(r,w))
                    self.thread.start()
                def fake(self,r,w):
                    with os.fdopen(r,"rb") as reader,os.fdopen(w,"wb") as writer:
                        text_bag.append(reader.read())
                        writer.write(fixture_wave());writer.flush()
                    done.set()
                def poll(self):return 0 if done.is_set() else None
                def close(self):
                    events.append("close");self.thread.join(1)
            def spawn(cmd,*,cwd,output,input_stream):
                self.assertEqual(Path(cmd[-1]),root/"ella_voice_synth_child.py")
                self.assertEqual(cwd,root)
                events.append("spawn")
                return Process(os.dup(input_stream.fileno()),os.dup(output.fileno()))
            with patch("ella_voice_reply._python_executable",return_value=str(Path(os.sys.executable).resolve())):
                audio=PiperPipeSynth(root,spawn=spawn,timeout=2)("Dummy pipe reply.",threading.Event(),Revision())
            self.assertEqual(text_bag,[b"Dummy pipe reply."])
            self.assertEqual(events,["spawn","close"])
            self.assertEqual(audio,fixture_wave())
            self.assertEqual({p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()},
                  {"ella_voice_synth_child.py","models/piper/en_US-amy-medium.onnx","models/piper/en_US-amy-medium.onnx.json"})

    def test_missing_piper_fails_before_spawning(self):
        with tempfile.TemporaryDirectory() as directory:
            called=[]
            with self.assertRaises(VoiceUnavailable):
                PiperPipeSynth(directory,spawn=lambda *a,**k:called.append(True))("Dummy",threading.Event(),Revision())
            self.assertEqual(called,[])

if __name__=="__main__":
    unittest.main(verbosity=2)
