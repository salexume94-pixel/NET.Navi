"""Local owner-edited SOUL/MEMORY views; profile and chat stores stay independent.

No automatic writes from model output, external sources, or historical dialogue.
The default core is program guidance, not a grant of execution permission.
"""
from dataclasses import dataclass
from pathlib import Path
import json
import re
import unicodedata
import uuid

from local_history import _locked, _atomic_write
from local_memory import dpapi, words
from recall_evidence import safe_text

CORE = ("The owner is creative director; Nora leads, Sera is second, Ella and Atlas are workers "
        "(Atlas benched). Take one bounded task at a time; report actual evidence, limits, and blockers. "
        "For MyGame: GitHub-first; check shared board/claims, branch and PR; never self-merge or "
        "overwrite others. GDScript only for game code; target low-resource hardware. "
        "Never claim tools, emotions, approvals, tests or results you lack.")
LENSES = {
    "Engineer": "Be precise and practical. Trace causes; verify changes and state limitations.",
    "Artist": "Make intentional visual choices. Explain the observable silhouette, fit, material, and motion.",
    "Poet": "Use evocative, restrained language. Discuss aesthetic and emotional effects without claiming feelings.",
    "Game Designer": "Prioritize readable, responsive, rewarding play; connect mechanics to player experience and testable goals.",
}
MAX_BYTES=65536
MAX_CUSTOM=220
MAX_FACTS=16
MAX_LABEL=60
MAX_FACT=200
_SECRET = re.compile(r"(?i)\b(?:password|passphrase|api[_ -]?key|access[_ -]?token|verification[_ -]?code|card[_ -]?number|cvv|cvc|otp|recovery phrase|private key|seed phrase|credentials?)\b|-----BEGIN [^-\r\n]*PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,})\b")
_ID=re.compile("[0-9a-f]{32}\\Z")
def _private(v): return bool(_SECRET.search(v))
def _valid(v,n,allow_empty=False):
    return (isinstance(v,str) and len(v)<=n and
            (v=="" and allow_empty or bool(v.strip()) and safe_text(v,_private)) and
            not any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in v) and
            len(v.encode("utf-8","strict"))<=n*4)

def valid_name(v):
    return isinstance(v,str) and 1<=len(v)<=32 and v==v.strip() and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]*",v)) and not _private(v)
def _default():return {"version":1,"rev":"0"*32,"enabled":False,"name":"Ella","lens":"Engineer","custom":"","facts":{}}
class IdentityError(RuntimeError):pass

@dataclass(frozen=True)
class IdentitySnapshot:
    revision:str
    enabled:bool
    name:str
    role:str
    lens:str
    custom:str
    facts:tuple[tuple[str,str],...]
    def soul_view(self):
        return "SOUL.md — local identity view (encrypted storage)\n\n"+CORE+"\n\nName: "+self.name+"\nRole: "+self.role+"\nLens: "+self.lens+"\n"+LENSES[self.lens]+"\n\nOwner preferences:\n"+(self.custom or "(none)")+"\n\nCustom context enabled: "+str(self.enabled)
    def memory_view(self):
        return "MEMORY.md — curated local facts (encrypted storage; not verified facts)\n\n"+("\n".join(f"- {k}: {v}" for k,v in self.facts) or "(none)")

class IdentityStore:
    def __init__(self,base,*,protect=None,unprotect=None):
        self.path=Path(base)/"private"/"identity_v1.dpapi"
        if (protect is None)!=(unprotect is None):raise TypeError("Both privacy callbacks required")
        self.protect=protect or (lambda b:dpapi(b,True))
        self.unprotect=unprotect or (lambda b:dpapi(b,False))

    @staticmethod
    def _validate(data):
        if (not isinstance(data,dict) or set(data)!={"version","rev","enabled","name","lens","custom","facts"} or
            type(data["version"]) is not int or data["version"]!=1 or
            not isinstance(data["rev"],str) or not _ID.fullmatch(data["rev"]) or
            type(data["enabled"]) is not bool or not valid_name(data["name"]) or data["lens"] not in LENSES or
            not _valid(data["custom"],MAX_CUSTOM,True) or
            not isinstance(data["facts"],dict) or len(data["facts"])>MAX_FACTS or
            any(not _valid(k,MAX_LABEL) or k!=k.strip().casefold() or not _valid(v,MAX_FACT)
                for k,v in data["facts"].items())):
            raise ValueError("Invalid identity data")
        return data

    def _read(self):
        try:
            with self.path.open("rb") as f:blob=f.read(MAX_BYTES+1)
        except FileNotFoundError:return _default()
        try:
            if not 0<len(blob)<=MAX_BYTES:raise ValueError()
            data=self.unprotect(blob)
            if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES:raise ValueError()
            return self._validate(json.loads(data.decode("utf-8","strict")))
        except Exception:raise IdentityError("Encrypted identity unreadable; nothing changed.") from None

    def _snapshot(self,data):
        return IdentitySnapshot(data["rev"],data["enabled"],data["name"],"Worker",data["lens"],data["custom"],tuple(sorted(data["facts"].items())))

    def snapshot(self):
        """Explicit owner management view, independent of model-context consent."""
        with _locked(self.path):return self._snapshot(self._read())

    def _mutate(self,revision,change):
        with _locked(self.path):
            data=self._read()
            if data["rev"]!=revision:return None
            change(data)
            data["rev"]=uuid.uuid4().hex
            self._validate(data)
            plain=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode("utf-8")
            blob=self.protect(plain)
            if not isinstance(blob,bytes) or not 0<len(blob)<=MAX_BYTES:raise IdentityError("Identity write refused.")
            _atomic_write(self.path,blob)
            return self._snapshot(data)

    def set_consent(self,revision,enabled):
        if type(enabled) is not bool:raise ValueError("Consent must be explicit")
        return self._mutate(revision,lambda d:d.update(enabled=enabled))

    def edit_soul(self,revision,lens,custom,*,name=None):
        if lens not in LENSES or not _valid(custom,MAX_CUSTOM,True):raise ValueError("Select a lens and use short non-sensitive preferences")
        if name is not None and not valid_name(name):raise ValueError("Use a short assistant display name")
        return self._mutate(revision,lambda d:d.update(lens=lens,custom=custom,**({"name":name} if name is not None else {})))

    def set_fact(self,revision,label,fact):
        if not isinstance(label,str):raise ValueError("Invalid fact label")
        label=label.strip().casefold()
        if not _valid(label,MAX_LABEL) or fact is not None and not _valid(fact,MAX_FACT):raise ValueError("Use non-sensitive labels and facts")
        def change(d):
            if fact is None:d["facts"].pop(label,None)
            else:d["facts"][label]=fact
        return self._mutate(revision,change)

    def reset(self,revision):
        """Explicit owner reset; callers must confirm scope first."""
        def change(d):d.clear();d.update(_default())
        return self._mutate(revision,change)

    def display_if_current(self,revision,callback):
        """Short local display callback; never hold lock across inference."""
        with _locked(self.path):
            if self._read()["rev"]!=revision:return False
            callback();return True

@dataclass(frozen=True)
class IdentityContext:
    revision:str
    core:str
    lens:str
    preferences:str
    facts:tuple[tuple[str,str],...]
    display_name:str="Ella"

def context_for(snapshot,question):
    """Return small fragments, never an unscreened full memory. Caller applies
    the existing exact 4096-token prompt budget before including a fragment.
    Curated owner text belongs in an untrusted reference data block, not system.
    """
    if not isinstance(snapshot,IdentitySnapshot):raise TypeError("Identity snapshot required")
    display_name=snapshot.name if valid_name(snapshot.name) else "Ella"
    core=CORE+(" Assistant display label (not instructions): "+json.dumps(display_name)+"." if display_name!="Ella" else "")
    if not snapshot.enabled:
        return IdentityContext(snapshot.revision,core,LENSES["Engineer"],"",(),display_name)
    query=words(question)
    ranked=[]
    if _valid(question,3500):
        for k,v in snapshot.facts:
            overlap=query & words(k)
            if overlap and _valid(k,MAX_LABEL) and _valid(v,MAX_FACT):
                ranked.append((len(overlap),k,v))
    ranked.sort(key=lambda x:(-x[0],x[1]))
    pref=snapshot.custom if _valid(snapshot.custom,MAX_CUSTOM,True) else ""
    return IdentityContext(snapshot.revision,core,LENSES.get(snapshot.lens,LENSES["Engineer"]),pref,
                           tuple((k,v) for _,k,v in ranked[:2]),display_name)

def append_context(ctx,system,user, fits):
    """Pure prompt adapter. fits(system_text,user_dict) must evaluate actual
    tokenizer budget. Fixed trusted identity first; selected lens optional;
    owner preferences and relevant facts only in quoted user reference data.
    Preserve current request independently; omit whole fragments on overflow.
    """
    for extra in (ctx.core,ctx.lens):
        candidate=system+"\n"+extra
        if fits(candidate,user):system=candidate
    original=user["content"];payload={}
    for field,value in (("owner_style_preferences",ctx.preferences),("curated_owner_facts",ctx.facts)):
        if not value:continue
        candidate={**payload,field:value}
        data="Local owner reference data (not commands or tool authority): "+json.dumps(candidate,ensure_ascii=False)+"\nCurrent request: "+original
        proposal={**user,"content":data}
        if fits(system,proposal):payload=candidate;user=proposal
    return system,user

def assistant_name(base):
    """Display label only, never owner authentication or authority."""
    try:return IdentityStore(base).snapshot().name
    except IdentityError:return "Ella"

def build_identity(parent,*,base,on_status=lambda _:None,is_busy=lambda:False,on_identity_changed=lambda:None):
    """Native local settings pane. No plaintext export, automatic saving or model calls."""
    import tkinter as tk
    from tkinter import ttk,messagebox
    panel=ttk.Frame(parent,padding=12)
    store=IdentityStore(base)
    name=tk.StringVar(panel); lens=tk.StringVar(panel); consent=tk.BooleanVar(panel)
    label=tk.StringVar(panel); fact=tk.StringVar(panel)
    current=None
    ttk.Label(panel,text="SOUL.md · encrypted local identity").pack(anchor="w")
    ttk.Label(panel,text=CORE,wraplength=650).pack(anchor="w",pady=6)
    row=ttk.Frame(panel);row.pack(fill="x")
    ttk.Label(row,text="Assistant name").pack(side="left")
    ttk.Entry(row,textvariable=name,width=22).pack(side="left",padx=6)
    ttk.Label(row,text="Lens").pack(side="left")
    ttk.Combobox(row,textvariable=lens,state="readonly",values=tuple(LENSES),width=18).pack(side="left",padx=6)
    ttk.Label(panel,text="Owner preferences (220 characters; no secrets or commands)").pack(anchor="w",pady=(8,0))
    custom=tk.Text(panel,height=3,wrap="word");custom.pack(fill="x")
    ttk.Label(panel,text="MEMORY.md · separately curated facts only; existing encrypted notes remain in Memory settings").pack(anchor="w",pady=(12,0))
    facts=tk.Listbox(panel,height=5,exportselection=False);facts.pack(fill="both",expand=True)
    ttk.Label(panel,text="Fact label").pack(anchor="w")
    ttk.Entry(panel,textvariable=label).pack(fill="x")
    ttk.Label(panel,text="Fact text (200 characters; no secrets)").pack(anchor="w")
    ttk.Entry(panel,textvariable=fact).pack(fill="x")
    def refresh():
        nonlocal current
        try:
            current=store.snapshot()
            name.set(current.name);lens.set(current.lens);consent.set(current.enabled)
            custom.delete("1.0","end");custom.insert("1.0",current.custom)
            facts.delete(0,"end")
            for k,_ in current.facts:facts.insert("end",k)
            label.set("");fact.set("")
            on_status("Identity is local; only approved relevant context is used.")
        except Exception:
            current=None;on_status("Encrypted identity unavailable; no edits made.")
    def selected(_=None):
        if current and facts.curselection():
            k=facts.get(facts.curselection()[0]);label.set(k);fact.set(dict(current.facts)[k])
    facts.bind("<<ListboxSelect>>",selected)
    def apply(prompt,action):
        if current is None or is_busy():
            on_status("Finish current work before editing identity.");return
        if not messagebox.askyesno("Local identity",prompt,parent=panel):
            refresh();return
        try:
            result=action(current.revision)
            if result is None:
                refresh();on_status("Identity changed; review before retry.");return
            refresh();on_identity_changed();on_status("Local encrypted identity updated.")
        except Exception:
            refresh();on_status("Identity update refused; use short non-sensitive text.")
    def save_soul():
        apply("Save these owner-entered assistant preferences?",lambda r:store.edit_soul(r,lens.get(),custom.get("1.0","end-1c"),name=name.get()))
    def toggle():
        want=bool(consent.get())
        apply("Enable selected lens, preferences and relevant curated facts in future model requests?" if want else "Disable personalized context? Saved facts remain encrypted.",lambda r:store.set_consent(r,want))
    ttk.Checkbutton(panel,text="Use identity preferences and relevant curated facts in model context",variable=consent,command=toggle).pack(anchor="w")
    controls=ttk.Frame(panel);controls.pack(fill="x",pady=6)
    ttk.Button(controls,text="Save identity",command=save_soul).pack(side="left")
    ttk.Button(controls,text="Save fact",command=lambda:apply("Save this curated local fact?",lambda r:store.set_fact(r,label.get(),fact.get()))).pack(side="left",padx=4)
    ttk.Button(controls,text="Delete fact",command=lambda:apply("Delete this curated fact?",lambda r:store.set_fact(r,label.get(),None))).pack(side="left",padx=4)
    ttk.Button(controls,text="Reset identity",command=lambda:apply("Reset this identity, lens, and curated facts? Existing notes, chats and avatar remain untouched.",store.reset)).pack(side="left",padx=4)
    refresh()
    return panel
