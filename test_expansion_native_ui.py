"""Native Tk workspace smoke. Dummy worker/voice and temporary data only."""
import sys,tempfile,tkinter as tk
from pathlib import Path
from datetime import datetime,timezone,timedelta
from chat_spaces import ChatSpaces
from ella_desktop import Desktop
from test_desktop_native_ui import FakeVoice,FakeWorker

def main(preview=False):
    with tempfile.TemporaryDirectory() as d:
        base=Path(d);store=ChatSpaces(base/"private",lambda x:b"TEST"+x,lambda x:x[4:])
        root=tk.Tk();app=Desktop(root,store,FakeWorker(),base=base,preview=True,voice=FakeVoice())
        root.update()
        chat=app.active
        for name in ("Identity","Approvals","Activity","Inbox","Settings"):
            app.show_panel(name);root.update()
            assert app._panel_name==name,(name,app.status.get())
            assert app.settings is not None
            app.navigate(-1);root.update()
            assert app.active==chat
        identity=app.identity.snapshot()
        app.identity.edit_soul(identity.revision,"Engineer","",name="Nova")
        app.refresh_assistant_identity();root.update()
        assert app.ella_name.cget("text")=="Nova"
        assert app.profile_btn.cget("text")=="Owner"
        past=(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()
        reminder=app.activity_store.create("Synthetic reminder",past)
        assert reminder in app.activity_store.poll_due()
        assert not app.activity_store.poll_due()
        file=base/"study.txt";file.write_text("Synthetic study content.")
        request=app.permission_supervisor.propose_read(file,chat)
        grant=app.permission_supervisor.decide(request,"once")
        receipt=app.permission_supervisor.execute_read(request,grant["grant_id"])
        assert receipt.status=="allowed"
        app.show_panel("Approvals");root.update()
        assert app._panel_name=="Approvals"
        print("Native workspace smoke PASS: real local DPAPI metadata; dummy model; no browser or microphone",flush=True)
        if preview:root.mainloop()
        else:app.close();app.poll()
if __name__=="__main__":main("--preview" in sys.argv)
