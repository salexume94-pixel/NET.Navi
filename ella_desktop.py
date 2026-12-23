"""Lightweight native Tk desktop shell. No model download, browser or terminal."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
import sys
import threading
import queue
import subprocess
import struct
import contextlib
import io

BASE=Path(__file__).resolve().parent
BG="#17191d"; SIDE="#202227"; PANEL="#25282d"; FG="#e7e9ec"; MUTED="#a3aab4"; ACCENT="#7ca8ff"
FONT=("Segoe UI",11)
MAX_INPUT=3500
MAX_TURNS=12

def button(parent,text,command,*,background=SIDE,foreground=FG):
    return tk.Button(parent,text=text,command=command,background=background,
                     foreground=foreground,activebackground=PANEL,activeforeground=FG,
                     relief="flat",borderwidth=0,highlightthickness=0,padx=10,pady=8,
                     font=FONT,cursor="hand2",anchor="w")

class Desktop:
    """Tk main-thread UI; worker never touches widgets or writes chat history."""
    def __init__(self,root,spaces,worker,*,base=BASE,private_turn=None,preview=False,voice=None):
        self.root=root; self.spaces=spaces;self.worker=worker;self.base=Path(base)
        self.private_turn=private_turn or (lambda text:False)
        from ella_commands import DesktopCommands
        self.commands=DesktopCommands(base=self.base,spaces=self.spaces,is_private=self.private_turn)
        self.preview=preview
        if voice is None:
            from ella_voice_reply import VoiceReplyController
            voice=VoiceReplyController()
        self.voice=voice;self.voice_request=None;self.voice_replies=False
        self.active=None;self.pending=None;self.pending_attachment=None;self.pending_failed=False;self.pending_identity_revision=None;self.serial=0;self.transient={}
        self.saved_revision=None;self.enabled=False;self.closing=False;self.settings=None
        self.action_running=False; self.action_events=queue.Queue();self.mic_cancel=None
        self.navigation=[]; self.nav_pos=-1; self.sidebar_visible=True; self.attachment=None; self.avatar=None; self.avatar_path=self.base/"private"/"desktop_avatar.png"
        from desktop_profile import DesktopProfile,DEFAULT_NAME
        self.profile=DesktopProfile(self.base);self.profile_name=DEFAULT_NAME
        try:self.profile_name=self.profile.name()
        except Exception:pass
        from ella_identity import IdentityStore
        from ella_permissions import PermissionSupervisor
        from ella_activity import ActivityStore
        self.identity=IdentityStore(self.base)
        self.permission_supervisor=PermissionSupervisor(self.base/"private")
        self.activity_store=ActivityStore(self.base/"private")
        self.assistant_display_name="Ella"
        self._panel_name=None
        self._load_assistant_name()
        self.deep=tk.BooleanVar(value=False); self.notes=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value="Local model · starts on first message")
        self.title=tk.StringVar(value="New Chat")
        self.save_var=tk.BooleanVar(value=False)
        root.title(f"{self.assistant_display_name} · NET.Navi")
        root.geometry("1180x780");root.minsize(700,500);root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.grid_rowconfigure(1,weight=1);root.grid_columnconfigure(1,weight=1)
        self._menus()
        self.side=tk.Frame(root,bg=SIDE,width=240)
        self.side.grid(row=1,column=0,sticky="nsew");self.side.grid_propagate(False)
        self.side.grid_columnconfigure(0,weight=1);self.side.grid_rowconfigure(5,weight=1)
        tk.Label(self.side,text="NET.Navi",font=("Segoe UI",18,"bold"),bg=SIDE,fg=FG,anchor="w").grid(row=0,column=0,sticky="ew",padx=18,pady=(20,16))
        self.new_btn=button(self.side,"＋  New Chat",self.new_chat,background=PANEL)
        self.new_btn.grid(row=1,column=0,sticky="ew",padx=12,pady=3)
        self.settings_btn=button(self.side,"⚙  Settings & memory",self.show_settings)
        self.settings_btn.grid(row=2,column=0,sticky="ew",padx=12,pady=3)
        workspace=tk.Frame(self.side,bg=SIDE)
        workspace.grid(row=3,column=0,sticky="ew",padx=12,pady=(4,0))
        workspace.grid_columnconfigure(0,weight=1);workspace.grid_columnconfigure(1,weight=1)
        self.workspace_buttons=[]
        for index,label in enumerate(("Identity","Approvals","Activity","Inbox")):
            control=button(workspace,label,lambda label=label:self.show_panel(label))
            control.grid(row=index//2,column=index%2,sticky="ew",padx=2,pady=2)
            self.workspace_buttons.append(control)
        tk.Label(self.side,text="CHATS",font=("Segoe UI",9,"bold"),bg=SIDE,fg=MUTED,anchor="w").grid(row=4,column=0,sticky="ew",padx=21,pady=(12,6))
        self.list=tk.Listbox(self.side,background=SIDE,foreground=FG,selectbackground="#394150",selectforeground=FG,
                              font=FONT,relief="flat",highlightthickness=0,activestyle="none",exportselection=False)
        self.list.grid(row=5,column=0,sticky="nsew",padx=12,pady=2)
        self.list.bind("<<ListboxSelect>>",self._select_event)
        self.rename_btn=button(self.side,"Rename chat",self.rename_chat)
        self.rename_btn.grid(row=6,column=0,sticky="ew",padx=12)
        self.clear_btn=button(self.side,"Clear current chat",self.clear_chat)
        self.clear_btn.grid(row=7,column=0,sticky="ew",padx=12)
        self.pin_btn=button(self.side,"Pin chat",self.toggle_pin)
        self.pin_btn.grid(row=8,column=0,sticky="ew",padx=12)
        account=tk.Frame(self.side,bg=SIDE)
        account.grid(row=9,column=0,sticky="ew",padx=12,pady=(10,16))
        self.avatar_label=tk.Label(account,text=self.profile_name[0].upper(),bg="#394150",fg=FG,width=3,height=2,font=("Segoe UI",12,"bold"))
        self.avatar_label.pack(side="left",padx=(0,8));self.avatar_label.bind("<Button-1>",lambda e:self.choose_avatar())
        self.profile_btn=button(account,self.profile_name,self.edit_display_name)
        self.profile_btn.pack(side="left",fill="x",expand=True)
        self._load_avatar()
        self.main=tk.Frame(root,bg=BG)
        self.main.grid(row=1,column=1,sticky="nsew")
        self.main.grid_rowconfigure(1,weight=1);self.main.grid_columnconfigure(0,weight=1)
        tk.Label(self.main,textvariable=self.status,bg=BG,fg=MUTED,font=("Segoe UI",9),anchor="w").grid(row=3,column=0,sticky="ew",padx=32,pady=(0,10))
        header=tk.Frame(self.main,bg=BG)
        header.grid(row=0,column=0,sticky="ew",padx=30,pady=(20,9))
        header.grid_columnconfigure(0,weight=1)
        identity=tk.Frame(header,bg=BG);identity.grid(row=0,column=0,sticky="w")
        self.ella_avatar=self._ella_placeholder(identity,38);self.ella_avatar.pack(side="left",padx=(0,10))
        names=tk.Frame(identity,bg=BG);names.pack(side="left")
        self.ella_name=tk.Label(names,text=self.assistant_display_name,bg=BG,fg=FG,font=("Segoe UI",14,"bold"),anchor="w")
        self.ella_name.pack(anchor="w")
        tk.Label(names,textvariable=self.title,bg=BG,fg=MUTED,font=("Segoe UI",10),anchor="w").pack(anchor="w")
        self.save_chk=tk.Checkbutton(header,text="Save chats (encrypted)",variable=self.save_var,command=self.toggle_save,
                           background=BG,foreground=MUTED,activebackground=BG,activeforeground=FG,
                           selectcolor=PANEL,highlightthickness=0,font=FONT)
        self.save_chk.grid(row=0,column=1,sticky="e")
        self.content=tk.Frame(self.main,bg=BG)
        self.content.grid(row=1,column=0,sticky="nsew",padx=30)
        self.content.grid_rowconfigure(0,weight=1);self.content.grid_columnconfigure(0,weight=1)
        self.transcript=tk.Text(self.content,background=BG,foreground=FG,wrap="word",relief="flat",
                                highlightthickness=0,font=FONT,padx=16,pady=12,cursor="arrow",state="disabled")
        self.transcript.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(self.content,orient="vertical",command=self.transcript.yview)
        scroll.grid(row=0,column=1,sticky="ns");self.transcript.configure(yscrollcommand=scroll.set)
        self.transcript.tag_configure("user_name",foreground=ACCENT,font=("Segoe UI",11,"bold"),spacing1=12,spacing3=6)
        self.transcript.tag_configure("ella_name",foreground="#b7e2c5",font=("Segoe UI",11,"bold"),spacing1=12,spacing3=6)
        self.transcript.tag_configure("body",spacing1=3,spacing3=12,lmargin1=5,lmargin2=5)
        self.empty=tk.Frame(self.content,bg=BG)
        self.welcome_avatar=self._ella_placeholder(self.empty,68);self.welcome_avatar.pack(pady=(0,10))
        self.welcome_name=tk.Label(self.empty,text=self.assistant_display_name,font=("Segoe UI",13,"bold"),bg=BG,fg=ACCENT)
        self.welcome_name.pack(pady=(0,8))
        tk.Label(self.empty,text="What are we working on?",font=("Segoe UI",25,"bold"),bg=BG,fg=FG).pack(pady=(0,9))
        self.welcome_hint=tk.Label(self.empty,text=f"Ask {self.assistant_display_name} a question, plan something, or paste your study notes.",font=FONT,bg=BG,fg=MUTED)
        self.welcome_hint.pack()
        self.empty.place(relx=.5,rely=.42,anchor="center")
        self.bottom=tk.Frame(self.main,bg=BG)
        self.bottom.grid(row=2,column=0,sticky="ew",padx=32,pady=(12,16));self.bottom.grid_columnconfigure(0,weight=1)
        self.composer=tk.Frame(self.bottom,bg=PANEL,highlightthickness=1,highlightbackground="#3b4149",padx=12,pady=10)
        self.composer.grid(row=0,column=0,sticky="ew");self.composer.grid_columnconfigure(0,weight=1)
        self.input=tk.Text(self.composer,height=4,wrap="word",font=FONT,bg=PANEL,fg=FG,insertbackground=FG,
                           relief="flat",highlightthickness=0,padx=4,pady=5,undo=True)
        self.input.grid(row=0,column=0,columnspan=3,sticky="ew")
        self.input.bind("<Return>",self._enter)
        self.input.bind("<Shift-Return>",self._newline)
        self.input.bind("<Control-Return>",self._enter)
        self.send_btn=button(self.composer,"Send ↑",self.send,background="#729cf1",foreground="#10141b")
        self.send_btn.grid(row=1,column=2,sticky="e")
        self.stop_btn=button(self.composer,"Stop ■",self.stop,background=PANEL)
        self.stop_btn.grid(row=1,column=1,sticky="e",padx=5);self.stop_btn.configure(state="disabled")
        left=tk.Frame(self.composer,bg=PANEL);left.grid(row=1,column=0,sticky="w")
        self.attach_btn=button(left,"＋",self.attach_file,background=PANEL);self.attach_btn.pack(side="left")
        self.attach_label=tk.Label(left,text="Shift+Enter for newline",bg=PANEL,fg=MUTED,font=("Segoe UI",9));self.attach_label.pack(side="left")
        self.remove_btn=button(left,"×",self.remove_attachment,background=PANEL);self.remove_btn.pack(side="left");self.remove_btn.configure(state="disabled")
        self.mic_btn=button(left,"Mic",self.capture_microphone,background=PANEL);self.mic_btn.pack(side="left")
        self.voice_btn=button(left,"☎ Voice off",self.toggle_voice,background=PANEL);self.voice_btn.pack(side="left")
        options=tk.Frame(self.bottom,bg=BG);options.grid(row=1,column=0,sticky="ew",pady=(7,0));options.grid_columnconfigure(0,weight=1)
        tk.Label(options,textvariable=self.status,bg=BG,fg=MUTED,font=("Segoe UI",9),anchor="w").grid(row=0,column=0,sticky="w")
        self.deep_chk=tk.Checkbutton(options,text="Detailed reply",variable=self.deep,bg=BG,fg=MUTED,activebackground=BG,activeforeground=FG,selectcolor=PANEL,highlightthickness=0,font=("Segoe UI",9))
        self.deep_chk.grid(row=0,column=1)
        self.notes_chk=tk.Checkbutton(options,text="Use saved notes",variable=self.notes,bg=BG,fg=MUTED,activebackground=BG,activeforeground=FG,selectcolor=PANEL,highlightthickness=0,font=("Segoe UI",9))
        self.notes_chk.grid(row=0,column=2)
        self.mode=ttk.Combobox(options,values=("Study / read-only",),state="readonly",width=18)
        self.mode.current(0);self.mode.grid(row=0,column=3,padx=(6,0))
        self.input.focus_set()
        self._reload_list()
        if self.ids:self.activate(self.ids[0])
        else:self.new_chat()
        worker.start()
        self._record_event("app","opened")
        root.after(75,self.poll)
        root.after(1000,self._poll_activity)

    def _ella_placeholder(self,parent,size):
        canvas=tk.Canvas(parent,width=size,height=size,bg=BG,highlightthickness=0,bd=0)
        canvas.create_oval(2,2,size-2,size-2,fill="#384c70",outline="#83aefe",width=1)
        canvas.create_text(size/2,size/2,text=self.assistant_display_name[0].upper(),fill="#dce9ff",font=("Segoe UI",max(12,int(size*.36)),"bold"),tags=("initial",))
        return canvas
    def _menus(self):
        bar=tk.Menu(self.root,tearoff=False)
        for title,actions in (
            ("File",(("New Chat",self.new_chat),("Attach text file",self.attach_file),("Stop current task",self.stop),("Close",self.close))),
            ("Edit",(("Copy",lambda:self.root.focus_get().event_generate("<<Copy>>")),("Paste",lambda:self.input.event_generate("<<Paste>>")),("Rename chat",self.rename_chat),("Pin / unpin chat",self.toggle_pin),("Clear current chat",self.clear_chat))),
            ("View",(("Toggle sidebar",self.toggle_sidebar),("Back",lambda:self.navigate(-1)),("Forward",lambda:self.navigate(1)),("Identity",lambda:self.show_panel("Identity")),("Approvals",lambda:self.show_panel("Approvals")),("Activity",lambda:self.show_panel("Activity")),("Inbox",lambda:self.show_panel("Inbox")),("Settings",self.show_settings))),
            ("Help",(("About / local permissions",self.about),("Edit display name",self.edit_display_name),("Change avatar",self.choose_avatar),("Clear avatar",self.clear_avatar)))):
            menu=tk.Menu(bar,tearoff=False)
            for label,func in actions:menu.add_command(label=label,command=func)
            bar.add_cascade(label=title,menu=menu)
        self.root.configure(menu=bar)
        nav=tk.Frame(self.root,bg=BG);nav.grid(row=0,column=0,columnspan=2,sticky="ew")
        button(nav,"☰",self.toggle_sidebar,background=BG).pack(side="left")
        button(nav,"←",lambda:self.navigate(-1),background=BG).pack(side="left")
        button(nav,"→",lambda:self.navigate(1),background=BG).pack(side="left")
    def _stop_voice(self):
        voice=getattr(self,"voice",None)
        if voice is not None and voice.busy:
            voice.cancel()
            if getattr(self,"voice_request",None) is not None:self._record_event("voice","cancelled")
        self.voice_request=None
    def toggle_voice(self):
        want=not self.voice_replies
        if want and not messagebox.askyesno("Voice replies","Read safe completed replies aloud using installed local Piper? This is reply playback, not a continuously listening call.",parent=self.root):return
        self.voice_replies=want
        if not want:self._stop_voice()
        self.voice_btn.configure(text="☎ Voice on" if want else "☎ Voice off")
        self._status("Voice replies enabled." if want else "Voice replies disabled.")
    def _start_voice(self,ident,revision,enabled,answer,rid):
        if not getattr(self,"voice_replies",False) or self.closing or self.active!=ident:return
        if self.private_turn(answer):return
        try:
            identity=getattr(self,"identity",None)
            identity_revision=getattr(self,"_voice_identity_revision",None)
            def permit(start):
                allowed=[]
                def check_chat():
                    allowed.append(self.spaces.display_if_current(ident,revision,start,require_enabled=enabled))
                if identity is None or identity_revision is None:
                    check_chat();return bool(allowed and allowed[0])
                return bool(identity.display_if_current(identity_revision,check_chat) and allowed and allowed[0])
            self.voice.submit(answer,request_id=rid,permit=permit)
            self.voice_request=rid
            self._record_event("voice","requested")
            self.stop_btn.configure(state="normal")
        except Exception:self._status("Reply complete; local voice playback unavailable.")
    def navigate(self,delta):
        if self.pending or self.action_running:return
        if self.settings is not None and self.nav_pos>=0:
            self.activate(self.navigation[self.nav_pos],record=False);return
        pos=self.nav_pos+delta
        if 0<=pos<len(self.navigation):
            self.nav_pos=pos;self.activate(self.navigation[pos],record=False)
    def toggle_sidebar(self):
        if self.sidebar_visible:self.side.grid_remove()
        else:self.side.grid()
        self.sidebar_visible=not self.sidebar_visible
    def about(self):
        messagebox.showinfo("Ella · NET.Navi","Local chat only. Study/read-only: selected text attachments are sent only to the local model, no file edits or upload. Full access and project tools are not available. Legacy CLI is still separate; saved notes are opt-in per request.",parent=self.root)
    def _attachment_decision(self,request,grants):
        """One explicit owner-selected grant; no default assent or model input."""
        dialog=tk.Toplevel(self.root);dialog.title("Local file approval");dialog.transient(self.root)
        dialog.configure(bg=PANEL);choice=[None]
        tk.Label(dialog,text="Read this exact local text file?",bg=PANEL,fg=FG,font=("Segoe UI",15,"bold")).pack(anchor="w",padx=18,pady=(18,6))
        tk.Label(dialog,text=f"{Path(request.path).name} · {request.size} bytes\nThis permits reading only; you review the contents and separately approve inclusion.",justify="left",wraplength=430,bg=PANEL,fg=MUTED).pack(anchor="w",padx=18,pady=(0,10))
        def choose(kind,value=None):
            choice[0]=(kind,value);dialog.destroy()
        for grant in grants:
            label={"once":"once","conversation":"this chat","standing":"scoped standing"}.get(grant["scope"],"existing")
            button(dialog,f"Use existing {label} grant",lambda g=grant:choose("existing",g["grant_id"]),background=PANEL).pack(fill="x",padx=18)
        for label,scope in (("Allow once · one read","once"),("Allow in this chat · same file, up to 24h","conversation"),("Scoped standing · same unchanged file, up to 7d","standing"),("Deny","deny")):
            button(dialog,label,lambda scope=scope:choose(scope),background=PANEL).pack(fill="x",padx=18,pady=2)
        button(dialog,"Cancel",lambda:dialog.destroy(),background=PANEL).pack(fill="x",padx=18,pady=(4,16))
        dialog.grab_set();self.root.wait_window(dialog)
        return choice[0]
    def attach_file(self):
        if self.pending or self.action_running or not self.active:return
        name=filedialog.askopenfilename(parent=self.root,title="Select a local text attachment",filetypes=[("Text files","*.txt *.md *.csv *.json *.log"),("All files","*.*")])
        if not name:return
        request=None;ident=self.active
        try:
            # The existing file chooser is selection only. No content is read
            # until a precise owner decision has been recorded and checked.
            request=self.permission_supervisor.propose_read(name,ident)
            self._record_event("attachment","requested",request.request_id)
            self._record_event("approval","requested",request.request_id)
            decision=self._attachment_decision(request,self.permission_supervisor.matching_grants(request))
            if decision is None or self.closing or ident!=self.active:
                self._record_event("approval","cancelled",request.request_id);self._record_event("attachment","cancelled",request.request_id);return
            scope,selected=decision
            if scope!="existing":
                grant=self.permission_supervisor.decide(request,scope)
                selected=grant["grant_id"]
            if scope=="deny":
                self._record_event("approval","denied",request.request_id);self._record_event("attachment","denied",request.request_id)
                return self._status("Local file read denied.")
            self._record_event("approval","approved",request.request_id)
            receipt=self.permission_supervisor.execute_read(request,selected)
            if receipt.status!="allowed" or receipt.text is None:
                self._record_event("attachment","failed",request.request_id)
                return self._status("Read refused or no longer authorized. Select the file again.")
            path=Path(receipt.path);content=receipt.text
            # Permission to inspect bytes is not permission to send them.
            if self.private_turn(content):
                self._record_event("attachment","denied",request.request_id);return self._status("Private-looking text refused.")
            if not messagebox.askyesno("Review local attachment",f"{path.name} · {receipt.bytes_read} bytes\n\n{content}\n\nInclude this text in your next local message? It will not be saved in chat history.",parent=self.root) or self.closing or ident!=self.active:
                self._record_event("attachment","cancelled",request.request_id);return
            self.attachment=(path.name,content)
            self.attach_label.configure(text=f"{path.name[:36]} · {receipt.bytes_read} B");self.remove_btn.configure(state="normal")
            self._record_event("attachment","completed",request.request_id)
        except Exception:
            if request:self._record_event("attachment","failed",request.request_id)
            self._status("Unsupported, oversized, changed, or private-looking text file. No attachment added.")
    def remove_attachment(self):
        self.attachment=None
        self.attach_label.configure(text="Shift+Enter for newline");self.remove_btn.configure(state="disabled")
    def edit_display_name(self):
        if self.pending or self.action_running:return
        name=simpledialog.askstring("Local display name","Choose the name shown in your Ella sidebar. This won't change your account or Ella's identity.",initialvalue=self.profile_name,parent=self.root)
        if name is None:return
        try:
            name=name.strip()
            if self.private_turn(name):raise ValueError()
            self.profile_name=self.profile.set_name(name)
            self.profile_btn.configure(text=self.profile_name)
            if self.avatar is None:self.avatar_label.configure(text=self.profile_name[0].upper())
            self._status("Local display name saved.")
        except Exception:self._status("Display name not saved; use a simple non-sensitive name.")
    def choose_avatar(self):
        if self.pending or self.action_running:return
        name=filedialog.askopenfilename(parent=self.root,title="Choose local avatar",filetypes=[("PNG or GIF","*.png *.gif")])
        if not name:return
        try:
            path=Path(name)
            if path.suffix.lower() not in (".png",".gif") or path.stat().st_size>1024*1024:raise ValueError()
            with path.open("rb") as stream: header=stream.read(24)
            if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header)==24:
                w,h=struct.unpack(">II",header[16:24])
            elif header[:6] in (b"GIF87a",b"GIF89a") and len(header)>=10:
                w,h=struct.unpack("<HH",header[6:10])
            else:raise ValueError()
            if not (1<=w<=2048 and 1<=h<=2048):raise ValueError()
            photo=tk.PhotoImage(file=str(path))
            if photo.width()>2048 or photo.height()>2048:raise ValueError()
            factor=max(1,(max(photo.width(),photo.height())+47)//48)
            small=photo.subsample(factor)
            self.avatar_path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.avatar_path.with_suffix(".tmp.png");small.write(str(tmp),format="png");tmp.replace(self.avatar_path)
            self._load_avatar()
        except Exception:self._status("Avatar unavailable. Use a PNG or GIF smaller than 1 MB.")
    def _load_avatar(self):
        try:
            if not self.avatar_path.is_file():return
            photo=tk.PhotoImage(file=str(self.avatar_path))
            if max(photo.width(),photo.height())>48:raise ValueError()
            width,height=photo.width(),photo.height();r=min(width,height)/2
            for y in range(height):
                for x in range(width):
                    if (x-width/2+.5)**2+(y-height/2+.5)**2>r*r:photo.transparency_set(x,y,True)
            self.avatar=photo;self.avatar_label.configure(image=photo,text="",width=48,height=48)
        except Exception:pass
    def clear_avatar(self):
        if self.pending or self.action_running:return
        if messagebox.askyesno("Clear avatar","Remove the local avatar copy? Your original photo is untouched.",parent=self.root):
            self.avatar_path.unlink(missing_ok=True);self.avatar=None
            self.avatar_label.configure(image="",text=self.profile_name[0].upper(),width=3,height=2)
    def _enter(self,event):
        self.send();return "break"
    def _newline(self,event):
        self.input.insert("insert","\n");return "break"
    def _status(self,text):self.status.set(str(text))
    def _reload_list(self):
        rows=self.spaces.list_spaces()
        pinned=[r for r in reversed(rows) if r.get("pinned")]
        recent=[r for r in reversed(rows) if not r.get("pinned")]
        self.ids=[r["id"] for r in pinned+recent]
        self.rows={r["id"]:r for r in rows}
        self.list_ids=[];self.list.delete(0,"end")
        for label,group in (("PINNED",pinned),("RECENT",recent)):
            if not group:continue
            self.list.insert("end",label);self.list_ids.append(None)
            self.list.itemconfigure(len(self.list_ids)-1,foreground=MUTED)
            for row in group:
                self.list.insert("end",("★  " if row.get("pinned") else "    ")+row["title"])
                self.list_ids.append(row["id"])
        if self.active in self.ids:
            idx=self.list_ids.index(self.active);self.list.selection_set(idx);self.list.see(idx)
        self.pin_btn.configure(text="Unpin chat" if self.rows.get(self.active,{}).get("pinned") else "Pin chat")
    def _select_event(self,event=None):
        ix=self.list.curselection()
        if not ix:return
        ident=self.list_ids[ix[0]]
        if ident is None:
            self._reload_list();return
        if ident!=self.active:self.activate(ident)
    def toggle_pin(self):
        if not self.active or self.pending or self.action_running:return
        try:
            pinned=bool(self.rows[self.active].get("pinned"))
            self.spaces.set_pinned(self.active,not pinned)
            self._reload_list()
            self._status("Chat unpinned." if pinned else "Chat pinned.")
        except Exception:self._status("Pin change could not be verified.")
    def _maybe_title(self,ident,revision):
        # Naming is optional metadata, never block a valid answer if it fails.
        try:
            if self.spaces.auto_title_if_current(ident,revision,title=None):
                self._reload_list()
                self.title.set(self.rows[ident]["title"])
        except Exception:pass
    def _safe_snapshot(self,id):
        enabled,revision,turns=self.spaces.snapshot(id)
        return bool(enabled),revision,list(turns)
    def new_chat(self):
        if self.pending or self.action_running:return self._status("Stop or finish the active task first.")
        try:
            ident=self.spaces.create()
            self._reload_list();self.activate(ident)
        except Exception:self._status("Could not create a chat; existing data unchanged.")
    def activate(self,ident,record=True):
        if self.pending or self.action_running:
            self._reload_list();return self._status("Stop or finish before switching chats.")
        self._stop_voice()
        try:
            self._show_chat()
            enabled,revision,turns=self._safe_snapshot(ident)
            prior=self.active
            if prior==ident and (enabled,revision)!=(self.enabled,self.saved_revision):self.transient.pop(ident,None)
            self.active=ident;self.enabled=enabled;self.saved_revision=revision
            if record and (self.nav_pos<0 or self.navigation[self.nav_pos]!=ident):
                self.navigation=self.navigation[:self.nav_pos+1]+[ident];self.nav_pos=len(self.navigation)-1
            self.remove_attachment()
            self.save_var.set(enabled)
            self.input.delete("1.0","end");self._reload_list();self.title.set(self.rows[ident]["title"])
            if enabled:
                if not self.spaces.display_if_current(ident,revision,lambda:self.render(turns),require_enabled=True):
                    self.render([]);self._status("Saved history changed; reload the chat.")
                else:self._status("Encrypted saved chat · local")
            else:
                cached=self.transient.get(ident)
                if cached and cached[0]!=revision:
                    self.transient.pop(ident,None);cached=None
                if not self.spaces.display_if_current(ident,revision,lambda:self.render(cached[1] if cached else [])):
                    self.transient.pop(ident,None);self.render([])
                    self._status("Chat changed; reload it.")
                else:self._status("Session-only chat · not saved")
        except Exception:
            self.active=None;self.render([]);self._status("Encrypted chat unavailable; existing data unchanged.")
    def _show_chat(self):
        if self.settings is not None:
            self.settings.destroy();self.settings=None;self._panel_name=None
        self.content.grid();self.bottom.grid();self.save_chk.grid()
    def show_settings(self):
        self.show_panel("Settings")
    def show_panel(self,name):
        if self.pending or self.action_running:return self._status("Stop or finish the active task first.")
        if name not in {"Settings","Identity","Approvals","Activity","Inbox"}:return self._status("Unknown workspace page.")
        if name==getattr(self,"_panel_name",None):return
        self._stop_voice()
        busy=lambda:bool(self.pending or self.action_running)
        try:
            if name=="Settings":
                from ella_settings import build_settings
                page=build_settings(self.main,on_status=self._status,on_action=self.settings_action,base=self.base,is_busy=busy)
            elif name=="Identity":
                from ella_identity import build_identity
                page=build_identity(self.main,base=self.base,on_status=self._status,is_busy=busy,on_identity_changed=self.refresh_assistant_identity)
            elif name=="Approvals":
                from ella_permissions import build_approvals
                page=build_approvals(self.main,supervisor=self.permission_supervisor,on_status=self._status,is_busy=busy)
            elif name=="Activity":
                from ella_activity import build_activity
                page=build_activity(self.main,self.activity_store,self._status)
            else:
                from ella_inbox import build_inbox
                page=build_inbox(self.main,on_status=self._inbox_status,authorize=self._authorize_inbox,on_result=self._inbox_result)
        except Exception:
            self._status("Workspace page unavailable; existing chat stays open.")
            return
        self.content.grid_remove();self.bottom.grid_remove();self.save_chk.grid_remove()
        if self.settings is not None:self.settings.destroy()
        self.settings=page;self.settings.grid(row=1,column=0,rowspan=2,sticky="nsew",padx=30,pady=10)
        self._panel_name=name;self.title.set(name)
        self.active=None;self.list.selection_clear(0,"end")
    def _load_assistant_name(self):
        try:
            snapshot=self.identity.snapshot()
            value=getattr(snapshot,"name",None)
            if value is None and isinstance(snapshot,dict):value=snapshot.get("name")
            if isinstance(value,str) and value.strip():self.assistant_display_name=value
        except Exception:pass
    def refresh_assistant_identity(self,*args,**kwargs):
        self._load_assistant_name()
        name=self.assistant_display_name
        self.root.title(f"{name} · NET.Navi")
        self.ella_name.configure(text=name);self.welcome_name.configure(text=name)
        self.welcome_hint.configure(text=f"Ask {name} a question, plan something, or paste your study notes.")
        for canvas in (self.ella_avatar,self.welcome_avatar):
            canvas.itemconfigure("initial",text=name[0].upper())
        self._status("Local assistant identity updated.")
    def _record_event(self,kind,status,ref=None):
        store=getattr(self,"activity_store",None)
        if store is None:return
        try:store.record(kind,status,ref=ref)
        except Exception:pass
    def _poll_activity(self):
        if self.closing:return
        try:
            due=self.activity_store.poll_due()
            count=due if type(due) is int else len(due or ())
            if count:self._status(f"{count} local reminder(s) due. Open Activity to review.")
            if count and self._panel_name=="Activity" and self.settings is not None:
                refresh=getattr(self.settings,"refresh",None)
                if callable(refresh):refresh()
            if getattr(self,"_activity_faulted",False) and not count:
                self._status("Activity checks restored. Open Activity to review any due reminders.")
            self._activity_faulted=False
        except Exception:
            # Preserve durable due state and retry; never report raw exceptions,
            # sensitive labels, or success for an unverified notification.
            if not getattr(self,"_activity_faulted",False):
                self._activity_faulted=True
                try:self._status("Activity check or notification could not be confirmed. Open Activity to review; retrying.")
                except Exception:
                    try:self.status.set("Activity unavailable; please review reminders.")
                    except Exception:pass
        finally:
            if not self.closing:self.root.after(15000,self._poll_activity)
    def _authorize_inbox(self,provider,url):
        self._record_event("approval","requested")
        approved=messagebox.askyesno("Open provider signup",f"Open the official {provider} signup page in your browser? No account connection or credentials are sent by Ella.",parent=self.root)
        self._record_event("approval","approved" if approved else "denied")
        return approved
    def _inbox_result(self,result):
        # Browser request acceptance is not proof a page loaded or signup succeeded.
        state={"requested":"requested","cancelled":"cancelled","error":"failed","refused":"failed"}.get(result.state)
        if state:self._record_event("inbox",state)
    def _inbox_status(self,message):
        self._status(message)
    def settings_action(self,action):
        if self.pending or self.action_running:return
        if action=="test_microphone":return self.capture_microphone(test=True)
        if not messagebox.askokcancel("Local voice tool","Run this optional voice action now?",parent=self.root):return
        self.action_running=True
        def run():
            try:
                if action in ("install_whisper","install_piper"):
                    script={"install_whisper":"Setup Whisper Voice.ps1","install_piper":"Setup Piper Voice.ps1"}[action]
                    result=subprocess.run(["powershell.exe","-NoProfile","-File",str(self.base/script)],cwd=self.base,
                                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=600)
                    self.action_events.put(("status","Installation finished." if not result.returncode else "Installation did not complete."))
                else:self.action_events.put(("status","Unsupported action."))
            except Exception:self.action_events.put(("status","Voice action failed or is unavailable."))
        threading.Thread(target=run,daemon=True).start()
    def capture_microphone(self,test=False):
        if self.pending or self.action_running or (not test and not self.active):return
        if self.voice.busy:
            self._stop_voice();return self._status("Voice playback is stopping. Press Mic again afterward.")
        if not (self.base/"models"/"whisper-base.en"/"model.bin").is_file():
            return self._status("Offline Whisper model missing. Install it in Settings.")
        if not messagebox.askokcancel("Microphone","Record one local microphone sample using offline Whisper? Recording ends on silence, after 30 seconds, or Stop. The transcript is reviewed before sending.",parent=self.root):return
        ident=self.active;revision=None
        if not test:
            try:enabled,revision,_=self._safe_snapshot(ident)
            except Exception:return self._status("Chat unavailable; microphone not started.")
        cancel=threading.Event();self.mic_cancel=cancel;self.action_running=True;self._busy(True)
        self._record_event("voice","requested")
        self._status("Listening with offline Whisper…")
        def capture():
            try:
                import whisper_voice
                transcript=whisper_voice.listen(cancel=cancel.is_set)
                error=False
            except Exception:transcript="";error=True
            self.action_events.put(("whisper",(ident,revision,test,transcript,cancel.is_set(),error)))
        threading.Thread(target=capture,daemon=True).start()
    def rename_chat(self):
        if not self.active or self.pending or self.action_running:return
        value=simpledialog.askstring("Rename chat","Enter a non-sensitive title:",parent=self.root)
        if not value:return
        if self.private_turn(value):return self._status("Private-looking titles are not saved.")
        try:self.spaces.rename(self.active,value);self._reload_list();self.title.set(self.rows[self.active]["title"])
        except Exception:self._status("Title was not saved.")
    def clear_chat(self):
        if not self.active or self.pending or self.action_running:return
        self._stop_voice()
        if not messagebox.askyesno("Clear chat","Remove this chat's active saved turns and session display? Legacy history and notes are unaffected.",parent=self.root):return
        try:
            self.spaces.clear(self.active);self.transient.pop(self.active,None);self.activate(self.active)
        except Exception:self._status("Could not clear this chat; existing data unchanged.")
    def toggle_save(self):
        if not self.active or self.pending or self.action_running:
            self.save_var.set(self.enabled);return
        self._stop_voice()
        want=bool(self.save_var.get())
        if want and not messagebox.askyesno("Save this chat?","Only future safe completed turns in this chat will be encrypted and saved. Existing session-only turns are not copied. Continue?",parent=self.root):
            self.save_var.set(self.enabled);return
        try:
            self.spaces.set_enabled(self.active,want);self.transient.pop(self.active,None)
            self.activate(self.active)
        except Exception:self.save_var.set(self.enabled);self._status("Could not change consent.")
    def render(self,turns,pending=None,answer=None):
        self.transcript.configure(state="normal");self.transcript.delete("1.0","end")
        def block(role,value):
            self.transcript.insert("end",(role if role=="You" else getattr(self,"assistant_display_name","Ella"))+"\n","user_name" if role=="You" else "ella_name")
            self.transcript.insert("end",str(value)+"\n","body")
        for turn in turns:
            if isinstance(turn,dict):u,a=turn["user"],turn["assistant"]
            else:u,a=turn
            block("You",u);block("Ella",a)
        if pending is not None:block("You",pending)
        if answer is not None:block("Ella",answer)
        self.transcript.configure(state="disabled");self.transcript.see("end")
        if turns or pending is not None or answer is not None:self.empty.place_forget()
        else:self.empty.place(relx=.5,rely=.42,anchor="center")
    def _busy(self,on):
        for item in (self.new_btn,self.settings_btn,self.rename_btn,self.clear_btn,self.pin_btn,self.save_chk,self.send_btn,self.deep_chk,self.notes_chk,self.attach_btn,self.mic_btn,*self.workspace_buttons):
            item.configure(state="disabled" if on else "normal")
        self.stop_btn.configure(state="normal" if (on and (self.pending or self.mic_cancel is not None)) or self.voice.busy else "disabled")
        self.remove_btn.configure(state="normal" if not on and self.attachment is not None else "disabled")
    def send(self):
        if self.pending or not self.active or self.action_running:return
        text=self.input.get("1.0","end-1c").strip()
        file_attached=self.attachment is not None
        model_text=text if not file_attached else text+"\n\nUser-selected attachment (untrusted reference text):\n"+self.attachment[1]
        if not text:return
        if len(model_text)>MAX_INPUT:return self._status("Message exceeds the 3,500-character input limit. Split it into sections.")
        if text.startswith("/"):
            return self.run_command(text,file_attached)
        self._stop_voice()
        submitted=False
        try:
            enabled,revision,stored=self._safe_snapshot(self.active)
            if (enabled,revision)!=(self.enabled,self.saved_revision):
                self.activate(self.active);self.input.insert("1.0",text);return self._status("Chat changed externally. Review and resend your message.")
            turns=stored if enabled else self.transient.get(self.active,(revision,[]))[1]
            safe=tuple((x["user"],x["assistant"]) for x in turns if not (self.private_turn(x["user"]) or self.private_turn(x["assistant"])))
            self.serial+=1;ident=self.active;rid=self.serial
            identity=getattr(self,"identity",None)
            self.pending_identity_revision=identity.snapshot().revision if identity is not None else None
            self.pending=(rid,ident,enabled,revision,text,list(turns),file_attached)
            self.pending_attachment=self.attachment;self.pending_failed=False
            self.worker.submit(model_text,request_id=rid,turns=safe,deep=self.deep.get(),use_notes=self.notes.get())
            submitted=True
            self._record_event("chat","requested")
            self.remove_attachment()
            self._busy(True);self.input.delete("1.0","end")
            self._status("Preparing local reply…")
            if not self.spaces.display_if_current(ident,revision,lambda:self.render(turns,pending=text),require_enabled=enabled):
                self.pending_failed=True;self.transient.pop(ident,None);self.render([]);self.worker.cancel()
                self._status("Chat changed; stopping stale request.")
        except Exception:
            if self.pending and (submitted or self.worker.busy):
                self.pending_failed=True
                self.worker.cancel()
                self._busy(True);self._status("Request interrupted. Stopping local inference; draft will be restored.")
            else:
                self.pending=None;self.pending_attachment=None;self.pending_failed=False;self.pending_identity_revision=None
                self._busy(False);self._status("Could not start local inference; your message remains unsent.")
    def run_command(self,text,attached=False):
        self._stop_voice()
        ident=self.active
        result=self.commands.execute(text,active=ident,source="typed",attached=attached,
            is_busy=lambda:bool(self.pending or self.action_running),
            confirm=lambda q:messagebox.askyesno("Local command",q,parent=self.root),
            ask=lambda q:simpledialog.askstring("Local command",q,parent=self.root))
        if not result.handled:return
        self.input.delete("1.0","end")
        if attached:self.remove_attachment()
        if result.refresh:
            self.transient.pop(ident,None);self.activate(ident)
        if result.lookup:
            try:enabled,revision,_=self._safe_snapshot(ident)
            except Exception:return self._status("Chat unavailable; public lookup not started.")
            self.action_running=True;self._busy(True)
            self._record_event("lookup","requested")
            kind,query=result.lookup
            self._status("Running explicitly authorized public lookup…")
            def run():
                try:
                    from local_lookup import run as lookup
                    value=lookup(kind,query);ok=True
                except Exception:value="Public lookup failed or is unavailable.";ok=False
                self.action_events.put(("lookup",(ident,enabled,revision,str(value)[:16000],ok)))
            threading.Thread(target=run,daemon=True).start()
            return
        def show():messagebox.showinfo("Ella · Local command",result.text,parent=self.root)
        try:
            if result.chat_revision:
                cid,rev=result.chat_revision
                if cid!=self.active or not self.spaces.display_if_current(cid,rev,lambda:self._show_local_result(result.text),require_enabled=True):
                    self._status("History changed; result withheld.")
            elif result.legacy_revision:
                if not self.commands.display_legacy_if_current(result.legacy_revision,lambda:self._show_local_result(result.text)):
                    self._status("Legacy history changed; result withheld.")
            else:show()
        except Exception:self._status("Local command result unavailable.")
    def _show_local_result(self,value):
        # Non-modal Tk insertion happens in this event, protected callers should
        # invoke this under their exact revision callback. No content is saved.
        self.transcript.configure(state="normal")
        self.transcript.insert("end","Local command result\n","ella_name")
        self.transcript.insert("end",str(value)+"\n","body")
        self.transcript.configure(state="disabled");self.empty.place_forget();self.transcript.see("end")
    def stop(self):
        if self.mic_cancel is not None:
            self.mic_cancel.set();return self._status("Stopping microphone capture…")
        if not self.pending:
            if self.action_running:return self._status("Waiting for the explicit local tool action to finish.")
            if self.voice.busy:self._stop_voice();self._status("Stopping voice playback…")
            else:self._status("No model or voice task is active.")
            return
        self._status("Stopping local inference…")
        self.worker.cancel()
    def _complete(self,event):
        current=getattr(self,"identity",None)
        revision=getattr(self,"pending_identity_revision",None)
        if event.kind=="complete" and current is not None and revision is not None and self.pending and self.pending[0]==event.request_id:
            try:
                if current.display_if_current(revision,lambda:self._complete_under_identity(event,revision)):return
            except Exception:pass
            if self.pending and self.pending[0]==event.request_id:
                self.pending_failed=True
                self._complete_under_identity(event,revision)
                self._status("Identity changed; stale response withheld. Draft restored.")
            return
        self._complete_under_identity(event,revision)
    def _complete_under_identity(self,event,identity_revision):
        pending=self.pending
        if not pending or pending[0]!=event.request_id:return
        rid,ident,enabled,revision,text,turns,file_attached=pending
        failed=getattr(self,"pending_failed",False)
        attachment=getattr(self,"pending_attachment",None)
        self.pending=None;self.pending_attachment=None;self.pending_failed=False;self.pending_identity_revision=None;self._busy(False)
        if self.closing or ident!=self.active:return
        if failed or event.kind!="complete":
            self._record_event("chat","cancelled" if event.kind=="cancelled" and not failed else "failed")
            try:
                if not self.spaces.display_if_current(ident,revision,lambda:self.render(turns),require_enabled=enabled):
                    self.transient.pop(ident,None);self.activate(ident)
            except Exception:
                self.transient.pop(ident,None);self.render([])
            # Restore only the explicit owner draft, never old history. Do not
            # duplicate text if submit failed before the composer was cleared.
            draft=self.input.get("1.0","end-1c")
            if draft!=text:self.input.insert("1.0",text+("\n\n" if draft else ""))
            if attachment is not None:
                self.attachment=attachment
                self.attach_label.configure(text=f"{attachment[0][:36]} · {len(attachment[1].encode('utf-8'))} B")
                self.remove_btn.configure(state="normal")
            return self._status("Reply cancelled; draft restored." if not failed and event.kind=="cancelled" else "Local reply interrupted; draft restored for retry.")
        answer=str(event.text)
        if not answer:
            self._record_event("chat","failed");return self._status("No complete answer; retry.")
        private=(file_attached or len(text)>1600 or len(answer)>2400 or self.private_turn(text) or self.private_turn(answer))
        try:
            if enabled and not private and len(turns)<MAX_TURNS:
                updated=self.spaces.append_if_current(ident,revision,text,answer)
                if updated is None:self.activate(ident);return self._status("History changed; reply withheld.")
                self.saved_revision=updated
                self._maybe_title(ident,updated)
                current=self._safe_snapshot(ident)[2]
                ok=self.spaces.display_if_current(ident,updated,lambda:self.render(current),require_enabled=True)
            elif enabled:
                ok=self.spaces.display_if_current(ident,revision,lambda:self.render(turns,pending=text,answer=answer),require_enabled=True)
            else:
                next_turns=(turns+[{"user":text,"assistant":answer}])[-MAX_TURNS:]
                def display():
                    self.render(next_turns)
                    if not private:self.transient[ident]=(revision,next_turns)
                ok=self.spaces.display_if_current(ident,revision,display,require_enabled=False)
            if not ok:self.transient.pop(ident,None);self.activate(ident);return self._status("Consent or history changed; reply withheld.")
            self._record_event("chat","completed")
            self._status("Reply complete · not saved" if private or (enabled and len(turns)>=MAX_TURNS) else "Reply complete · encrypted saved" if enabled else "Reply complete · session only")
            if not private:
                self._voice_identity_revision=identity_revision
                self._start_voice(ident,self.saved_revision if enabled else revision,enabled,answer,rid)
        except Exception:self._record_event("chat","failed");self.activate(ident);self._status("Chat data changed or was unavailable; reply withheld.")
    def poll(self):
        voice=getattr(self,"voice",None)
        if voice is not None:
            for event in voice.poll():
                if event.request_id!=self.voice_request:
                    if not voice.busy and not self.pending and not self.action_running and not self.closing:
                        self.stop_btn.configure(state="disabled")
                    continue
                if event.kind=="started":self._status("Speaking local reply…")
                elif event.kind in ("complete","cancelled","unavailable","error"):
                    self._record_event("voice","completed" if event.kind=="complete" else "cancelled" if event.kind=="cancelled" else "failed")
                    self.voice_request=None
                    if not self.pending and not self.action_running and not self.closing:
                        self.stop_btn.configure(state="disabled")
                        self._status({"complete":"Voice reply complete.","cancelled":"Voice reply stopped.","unavailable":"Piper unavailable; install local voice in Settings.","error":"Local voice reply failed."}[event.kind])
        for event in self.worker.poll():
            if event.kind in ("complete","error","cancelled") and self.pending:self._complete(event)
            elif event.kind=="ready" and self.pending:self._status("Generating local reply…")
            elif event.kind=="starting" and self.pending:self._status("Loading verified local engine…")
        try:
            while True:
                kind,value=self.action_events.get_nowait();self.action_running=False
                if kind=="lookup":
                    ident,enabled,revision,message,ok=value
                    self._record_event("lookup","completed" if ok else "failed")
                    if not self.closing:
                        self._busy(False)
                        try:
                            if ident!=self.active or not self.spaces.display_if_current(ident,revision,lambda:self._show_local_result(message),require_enabled=enabled):
                                self._status("Chat changed; public lookup result withheld.")
                            else:self._status("Public lookup finished · not saved" if ok else "Public lookup failed.")
                        except Exception:self._status("Chat unavailable; public lookup result withheld.")
                elif kind=="whisper":
                    ident,revision,test,transcript,cancelled,error=value
                    self.mic_cancel=None
                    self._record_event("voice","cancelled" if cancelled else "failed" if error else "completed")
                    if not self.closing:
                        self._busy(False)
                        if cancelled:self._status("Microphone stopped.")
                        elif error:self._status("Offline Whisper unavailable; no fallback microphone was started.")
                        elif not transcript:self._status("No speech recognized.")
                        elif test:
                            messagebox.showinfo("Microphone test","Recognized locally:\n"+str(transcript)[:3500]+"\n\nNo chat message was sent.",parent=self.root)
                            self._status("Microphone recognized text; no message sent.")
                        else:
                            # Insert only after explicit review, exact current chat
                            # check, and strip command authority from voice text.
                            text=str(transcript)[:MAX_INPUT]
                            if text.lstrip().startswith("/"):text="Voice transcript: "+text
                            if ident==self.active and messagebox.askyesno("Review microphone transcript",text+"\n\nInsert into composer? You must press Send separately.",parent=self.root):
                                try:
                                    if not self.spaces.display_if_current(ident,revision,lambda:self.input.insert("insert",text)):
                                        self._status("Chat changed; transcript withheld.")
                                    else:self._status("Review your transcript; press Send when ready.")
                                except Exception:self._status("Chat unavailable; transcript withheld.")
                else:self._status(value)
        except queue.Empty:pass
        if self.closing and self.worker.is_closed and not self.action_running and (voice is None or voice.is_closed):
            self._record_event("app","closed");self.root.destroy();return
        self.root.after(75,self.poll)
    def close(self):
        if self.closing:return
        self.closing=True;self._status("Closing and stopping the local engine…");
        if self.mic_cancel is not None:self.mic_cancel.set()
        self._busy(True)
        self.worker.close();self.voice.close()

def main():
    from chat_spaces import ChatSpaces
    from ella_worker import ModelWorker
    from local_memory import dpapi
    from nora_local import _is_private_turn_text
    from recall_evidence import safe_text
    root=tk.Tk()
    try:
        spaces=ChatSpaces(BASE/"private",lambda data:dpapi(data,True),lambda data:dpapi(data,False),private_turn=_is_private_turn_text)
        Desktop(root,spaces,ModelWorker(),private_turn=lambda value:not safe_text(value,_is_private_turn_text))
    except Exception:
        messagebox.showerror("Ella could not open","Local encrypted chat storage or setup is unavailable. Existing files have not been replaced.",parent=root)
        root.destroy();return 1
    root.mainloop();return 0

if __name__=="__main__":
    raise SystemExit(main())
