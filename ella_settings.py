"""Embeddable, local NET.Navi settings panes. No model or subprocess starts here.

The shell owns inference, voice workers, and application lifetime. This module
preserves the old Control Center's personality and Notes formats and exposes
owner-click callbacks for its voice actions.
"""
from pathlib import Path
import os
import re
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox

BASE = Path(__file__).resolve().parent
DEFAULT = "Warm, gentle, conversational, and accurate. Adapt response length to my question."
TRAITS = ("Warmth", "Humor", "Directness", "Curiosity", "Proactivity")
TRAIT_MARKER = "\n\nPersonality traits (1-5):"
PRESETS = {
    "Gentle companion": "Warm, affectionate, gentle, conversational and playful.",
    "Professional assistant": "Precise, organized, proactive and concise.",
    "Creative collaborator": "Curious, imaginative, expressive and constructive.",
    "Default": DEFAULT,
}
COMPONENTS = (
    ("Qwen 3.5 4B", "models/Qwen3.5-4B-Q4_K_M.gguf"),
    ("Whisper English", "models/whisper-base.en/model.bin"),
    ("Piper Amy", "models/piper/en_US-amy-medium.onnx"),
    ("Windows speech helper", "LocalVoice.exe"),
)
VOICE_ACTIONS = (
    ("install_whisper", "Install Whisper recognition",
     "Download the optional Whisper model and install speech dependencies?"),
    ("install_piper", "Install Piper voice",
     "Download the optional Piper Amy model and install voice dependencies?"),
    ("test_microphone", "Test microphone recognition",
     "Activate the microphone for a local speech test? No model inference is needed."),
)

BG, PANEL, ENTRY, FG, MUTED, ACCENT = "#17191d", "#202227", "#111318", "#e4e5e7", "#aeb2ba", "#749cf2"
FONT = ("Segoe UI", 10)


def decode_personality(text):
    """Read legacy generated trait blocks without changing their text format."""
    base, sep, ratings = text.partition(TRAIT_MARKER)
    values = dict.fromkeys(TRAITS, 3)
    if sep:
        for name in TRAITS:
            match = re.search(r"\b" + re.escape(name) + r"=([1-5])\b", ratings)
            if match:
                values[name] = int(match.group(1))
    return base, values


def encode_personality(custom, ratings):
    custom = custom.split(TRAIT_MARKER, 1)[0].strip()
    if set(ratings) != set(TRAITS):
        raise ValueError("All five personality traits are required.")
    for value in ratings.values():
        if type(value) is not int or not 1 <= value <= 5:
            raise ValueError("Personality traits must be whole numbers from 1 to 5.")
    value = custom + TRAIT_MARKER + " " + ", ".join(
        f"{name}={ratings[name]}" for name in TRAITS
    ) + "."
    if len(value) > 1800:
        raise ValueError("Keep instructions and traits within 1800 characters.")
    return value


class PersonalityStore:
    def __init__(self, base=BASE):
        self.path = Path(base)/"private"/"personality.txt"

    def load(self):
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            text = DEFAULT
        return decode_personality(text)

    def save(self, custom, ratings):
        text = encode_personality(custom, ratings)
        # New unique sibling file avoids concurrent editors colliding on .tmp.
        # Do not create anything merely by reading or opening settings.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".personality-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)
        return text


class MemoryStore:
    """Read/write only the existing explicit encrypted Notes data source."""
    def __init__(self, base=BASE, notes_factory=None):
        self.path = Path(base)/"private"/"memory.dat"
        self._factory = notes_factory

    def _notes(self):
        if self._factory is not None:
            return self._factory(self.path)
        from local_memory import Notes
        return Notes(self.path)

    def items(self):
        # Notes itself owns encryption, locking and validation.
        return self._notes().items

    def change(self, key, value):
        return self._notes().change(key.strip(), None if value is None else value.strip())


def component_presence(base=BASE):
    """File presence only, not a health, signature, or model test."""
    root = Path(base)
    return [(name, (root/relative).is_file()) for name, relative in COMPONENTS]


def _label(parent, text="", *, color=FG, size=10, **kw):
    return tk.Label(parent, text=text, bg=PANEL, fg=color,
                    font=("Segoe UI", size), anchor="w", **kw)


def _button(parent, text, command, **kw):
    return tk.Button(parent, text=text, command=command, font=FONT,
                     bg="#30343c", fg=FG, activebackground="#414958",
                     activeforeground=FG, disabledforeground=MUTED,
                     relief="flat", bd=0, padx=12, pady=6, cursor="hand2", **kw)


def _text(parent, **kw):
    return tk.Text(parent, bg=ENTRY, fg=FG, insertbackground=FG,
                   selectbackground="#355a9c", selectforeground=FG,
                   wrap="word", relief="flat", bd=0, font=FONT, padx=9, pady=8, **kw)


class SettingsPane(tk.Frame):
    def __init__(self, parent, *, on_status=lambda s: None,
                 on_action=None, base=BASE, notes_factory=None,
                 is_busy=lambda: False):
        super().__init__(parent, bg=BG)
        if base is None:
            base = BASE
        self.base = Path(base)
        self.personality = PersonalityStore(self.base)
        self.memory = MemoryStore(self.base, notes_factory)
        self.on_status = on_status
        self.on_action = on_action
        self.is_busy = is_busy
        self._pages, self._nav = {}, {}
        self._active = None
        self._builders = {
            "Personality": self._personality,
            "Memory": self._memory,
            "Voice": self._voice,
            "System": self._system,
        }
        tk.Label(self, text="Control Center", bg=BG, fg=FG, font=("Segoe UI", 18, "bold"),
                 anchor="w").pack(fill="x", padx=12, pady=(8, 5))
        nav = tk.Frame(self, bg=BG)
        nav.pack(fill="x", padx=12, pady=(0, 8))
        for name in self._builders:
            btn = _button(nav, name, lambda name=name: self.show(name))
            btn.pack(side="left", padx=(0, 6))
            self._nav[name] = btn
        self._body = tk.Frame(self, bg=PANEL)
        self._body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.show("Personality")

    def _modal(self, title, msg, *, kind="error"):
        fn = messagebox.showerror if kind == "error" else messagebox.showinfo
        fn(title, msg, parent=self)

    def _allowed(self):
        if self.is_busy():
            self._modal("Ella is busy", "Finish the active request before changing local settings.")
            return False
        return True

    def _confirm(self, title, text):
        # The shell supplies live worker activity; recheck after modal delay.
        return self._allowed() and messagebox.askyesno(title, text, parent=self) and self._allowed()

    def show(self, name):
        if name not in self._builders:
            raise ValueError("Unknown settings section.")
        if self._active == name:
            return
        if self._active:
            self._pages[self._active].pack_forget()
            self._nav[self._active].configure(bg="#30343c")
        if name not in self._pages:
            page = tk.Frame(self._body, bg=PANEL, padx=15, pady=12)
            self._pages[name] = page
            self._builders[name](page)
        self._pages[name].pack(fill="both", expand=True)
        self._nav[name].configure(bg="#355a9c")
        self._active = name

    def _heading(self, page, title, desc):
        _label(page, title, size=15).pack(fill="x")
        _label(page, desc, color=MUTED, justify="left", wraplength=650).pack(fill="x", pady=(4, 10))

    def _personality(self, page):
        self._heading(page, "Customize Ella", "Choose a preset, set five independent traits, or edit your own instructions.")
        choice = tk.StringVar(page, "Choose preset")
        picker = ttk.Combobox(page, textvariable=choice, values=list(PRESETS), state="readonly")
        picker.pack(fill="x")
        traits = {}
        for name in TRAITS:
            row = tk.Frame(page, bg=PANEL)
            row.pack(fill="x", pady=1)
            _label(row, name, width=14).pack(side="left")
            value = tk.IntVar(row, 3)
            traits[name] = value
            tk.Scale(row, from_=1, to=5, resolution=1, variable=value, orient="horizontal",
                     showvalue=False, highlightthickness=0, bd=0, bg=PANEL, fg=FG,
                     troughcolor=ENTRY, activebackground=ACCENT, sliderrelief="flat").pack(side="left", fill="x", expand=True)
            _label(row, textvariable=value, width=4).pack(side="right")
        _label(page, "Additional instructions / current personality").pack(fill="x", pady=(9, 4))
        bar = tk.Frame(page, bg=PANEL)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        editor = _text(page, height=4)
        editor.pack(fill="both", expand=True)
        loaded = False

        def edit_text(value):
            editor.delete("1.0", "end")
            editor.insert("1.0", value)

        def load():
            nonlocal loaded
            try:
                base, ratings = self.personality.load()
                edit_text(base)
                for name, value in ratings.items():
                    traits[name].set(value)
                loaded = True
                save_btn.configure(state="normal")
                self.on_status("Personality loaded.")
            except (OSError, UnicodeError, ValueError) as exc:
                loaded = False
                save_btn.configure(state="disabled")
                self._modal("Personality unavailable", str(exc))

        def pick(_event=None):
            if choice.get() in PRESETS:
                edit_text(PRESETS[choice.get()])
        picker.bind("<<ComboboxSelected>>", pick)

        def save():
            if not loaded or not self._allowed():
                return
            try:
                self.personality.save(editor.get("1.0","end-1c"),
                                      {name:int(var.get()) for name,var in traits.items()})
                self.on_status("Personality saved. Applies to Ella's next response.")
            except (OSError, UnicodeError, ValueError) as exc:
                self._modal("Personality save failed", str(exc))

        _button(bar, "Reload saved", load).pack(side="left")
        save_btn = _button(bar, "Save personality", save)
        save_btn.pack(side="right")
        load()

    def _memory(self, page):
        self._heading(page, "Encrypted saved memories",
                      "Explicit remembered facts are separate from conversation history. Finish the active request before editing.")
        # Keep exact file reads and mutations behind Notes.
        box = tk.Frame(page, bg=PANEL)
        box.pack(fill="both",expand=True,pady=(0,8))
        listing = tk.Listbox(box, height=7, bg=ENTRY, fg=FG, selectbackground="#355a9c",
                             exportselection=False, relief="flat", bd=0, font=FONT)
        scroller = tk.Scrollbar(box, orient="vertical", command=listing.yview)
        listing.configure(yscrollcommand=scroller.set)
        listing.pack(side="left", fill="both",expand=True)
        scroller.pack(side="right",fill="y")
        label = tk.StringVar(page)
        _label(page, "Memory label").pack(fill="x")
        tk.Entry(page, textvariable=label, bg=ENTRY, fg=FG, insertbackground=FG, bd=0, relief="flat", font=FONT).pack(fill="x",ipady=6)
        _label(page, "Fact (up to 320 characters)").pack(fill="x",pady=(8,3))
        fact = _text(page,height=4)
        fact.pack(fill="x")
        bar = tk.Frame(page,bg=PANEL)
        bar.pack(fill="x",pady=(8,0))
        ready = False

        def fill_fact(value):
            fact.delete("1.0","end")
            fact.insert("1.0",value)

        def refresh():
            nonlocal ready
            try:
                notes = self.memory.items()
                listing.delete(0,"end")
                for key in sorted(notes):
                    listing.insert("end",key)
                ready = True
                for button in (save_btn,delete_btn):
                    button.configure(state="normal")
                self.on_status(f"{len(notes)} encrypted saved facts.")
            except Exception as exc:
                ready = False
                for button in (save_btn,delete_btn):
                    button.configure(state="disabled")
                self._modal("Memory unavailable",str(exc))

        def select(_event=None):
            if not listing.curselection():
                return
            key = listing.get(listing.curselection()[0])
            try:
                value = self.memory.items().get(key)
                if value is None:
                    refresh()
                    return
                label.set(key); fill_fact(value)
            except Exception as exc:
                self._modal("Memory unavailable",str(exc))
        listing.bind("<<ListboxSelect>>",select)

        def change(delete=False):
            if not ready:
                return
            key = label.get().strip()
            if not self._confirm("Memory editing",
                                 "Confirm Ella is idle and any other memory editor is closed before saving."):
                return
            if delete and not self._confirm("Delete memory","Forget this saved fact?"):
                return
            try:
                changed = self.memory.change(key,None if delete else fact.get("1.0","end-1c"))
                refresh()
                if delete and changed:
                    label.set(""); fill_fact("")
                self.on_status(("Saved fact deleted." if changed else "No matching fact to delete.")
                               if delete else "Saved fact updated.")
            except Exception as exc:
                self._modal("Memory update failed",str(exc))

        save_btn=_button(bar,"Save fact",change); save_btn.pack(side="left")
        delete_btn=_button(bar,"Delete fact",lambda:change(True)); delete_btn.pack(side="left",padx=6)
        _button(bar,"Refresh",refresh).pack(side="left")
        refresh()

    def _voice(self, page):
        self._heading(page,"Local voice tools","Optional speech components. Downloads and microphone access only start after you confirm.")
        for action,title,prompt in VOICE_ACTIONS:
            def run(action=action,prompt=prompt):
                if self.on_action is None or not self._confirm("Local voice action",prompt):
                    return
                try:
                    self.on_action(action)
                except Exception as exc:
                    self._modal("Voice action unavailable",str(exc))
            btn = _button(page,title,run)
            btn.pack(anchor="w",pady=5)
            if self.on_action is None:
                btn.configure(state="disabled")
        _label(page,"Voice tools use the shell's local worker." if self.on_action else
               "Voice setup and tests are unavailable until the local worker is connected.",
               color=MUTED,wraplength=620,justify="left").pack(fill="x",pady=10)

    def _system(self,page):
        self._heading(page,"Local configuration","Component file presence, not a runtime or safety test.")
        rows = tk.Frame(page,bg=PANEL)
        rows.pack(fill="x")
        def refresh():
            for child in rows.winfo_children():
                child.destroy()
            for name,present in component_presence(self.base):
                row=tk.Frame(rows,bg=PANEL)
                row.pack(fill="x",pady=4)
                _label(row,name).pack(side="left")
                _label(row,"Present" if present else "Not installed",color="#95cdb1" if present else MUTED).pack(side="right")
            self.on_status("Component file presence checked; readiness unverified.")
        _button(page,"Refresh file presence",refresh).pack(anchor="w",pady=(12,4))
        refresh()


def build_settings(parent, *, on_status=lambda s:None, on_action=None,
                   base=BASE, notes_factory=None, is_busy=lambda: False):
    """Return an embeddable SettingsPane; caller manages layout and lifetime.

    on_action is called on explicit confirmed owner clicks with one of
    install_whisper, install_piper, or test_microphone. The shell must schedule
    its actual asynchronous worker; this module never invokes external tools.
    """
    return SettingsPane(parent,on_status=on_status,on_action=on_action,
                        base=base,notes_factory=notes_factory,is_busy=is_busy)
