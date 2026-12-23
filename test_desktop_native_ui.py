"""Native Tk smoke only; synthetic model and synthetic isolated data. No user files."""
import sys, time, tempfile
from pathlib import Path
from types import SimpleNamespace
from collections import deque
from unittest.mock import patch
import tkinter as tk
from chat_spaces import ChatSpaces
from ella_desktop import Desktop
class FakeWorker:
    def __init__(self):self.events=deque();self.is_closed=False;self.calls=[]
    def start(self):return self
    def submit(self,text,**kwargs):
        self.calls.append((text,kwargs))
        self.events.append(SimpleNamespace(kind="complete",request_id=kwargs["request_id"],text="Synthetic local reply"))
    def poll(self):
        events=list(self.events);self.events.clear();return events
    def cancel(self):return True
    def close(self):self.is_closed=True
class FakeVoice:
    busy=False
    is_closed=False
    def cancel(self):return True
    def close(self):self.is_closed=True
    def poll(self):return []
    def submit(self,*a,**kw):raise AssertionError("Voice was not enabled.")
def smoke(preview=False):
    with tempfile.TemporaryDirectory() as workspace:
        path=Path(workspace);store=ChatSpaces(path,lambda x:b"TEST"+x,lambda x:x[4:])
        worker=FakeWorker();root=tk.Tk()
        app=Desktop(root,store,worker,base=path,preview=True,voice=FakeVoice())
        root.update()
        assert app.ella_name.cget("text")=="Ella"
        assert app.profile_btn.cget("text")=="Owner"
        assert app.ella_avatar is not app.avatar_label
        with patch("ella_desktop.simpledialog.askstring",return_value="Synthetic Profile"):
            app.edit_display_name()
        assert app.profile_btn.cget("text")=="Synthetic Profile"
        assert app.profile.name()=="Synthetic Profile"
        assert app.ella_name.cget("text")=="Ella"
        first=app.active
        app.input.insert("1.0","Line one\nLine two");app.send();app.poll();root.update()
        assert worker.calls[0][0]=="Line one\nLine two"
        assert "Synthetic local reply" in app.transcript.get("1.0","end")
        app.new_chat();second=app.active;assert first!=second
        app.toggle_pin();assert store.list_spaces()[1]["pinned"]
        assert app.list_ids[0] is None and app.list_ids[1]==second
        app.toggle_pin();assert not store.list_spaces()[1]["pinned"]
        assert "Synthetic local reply" not in app.transcript.get("1.0","end")
        app.navigate(-1);assert app.active==first
        assert "Synthetic local reply" in app.transcript.get("1.0","end")
        app.navigate(1);assert app.active==second
        app.toggle_sidebar();assert not app.sidebar_visible
        app.toggle_sidebar();assert app.sidebar_visible
        app.show_settings();root.update()
        app.navigate(-1);assert app.active==second
        assert app.settings is None
        print("Native Tk synthetic desktop smoke PASS",flush=True)
        if preview:
            app.title.set("New Chat — synthetic preview");root.mainloop()
        else:
            app.close();app.poll()
if __name__=="__main__":
    smoke("--preview" in sys.argv)
