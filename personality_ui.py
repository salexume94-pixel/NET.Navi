"""Local personality settings GUI using standard Windows Python Tk."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from local_memory import Notes
import subprocess
import sys


def console_python():
    executable = Path(sys.executable)
    if executable.name.lower() == 'pythonw.exe':
        executable = executable.with_name('python.exe')
    if not executable.is_file():
        raise FileNotFoundError(str(executable))
    return str(executable)

PATH = Path(__file__).resolve().parent / "private" / "personality.txt"
DEFAULT = "Warm, gentle, conversational, and accurate. Adapt response length to my question."

def main():
    root = tk.Tk()
    root.title("NET.Navi | Control Center")
    root.geometry("760x620")
    root.minsize(520, 460)
    header = ttk.Frame(root,padding=8)
    header.pack(fill="x")
    chat_process = None
    def open_chat():
        nonlocal chat_process
        if chat_process is not None and chat_process.poll() is None:
            messagebox.showinfo("Nora chat","Chat is already running.")
            return
        try:
            chat_process = subprocess.Popen([console_python(),str(PATH.parent.parent/"nora_local.py")],cwd=PATH.parent.parent,creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
            def check_start():
                if chat_process.poll() is not None:
                    messagebox.showerror("Chat exited",f"Chat exited with code {chat_process.returncode}. Run python nora_local.py in PowerShell to see details.")
            root.after(1500,check_start)
        except OSError as exc:
            messagebox.showerror("Chat launch failed",str(exc))
    ttk.Button(header,text="Chat with Ella",command=open_chat).pack(side="right")
    ttk.Label(header,text="NET.Navi",font=("Segoe UI",16)).pack(side="left")
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=8, pady=8)
    panel = ttk.Frame(tabs, padding=20)
    tabs.add(panel, text="Personality")
    buttons=ttk.Frame(panel)
    buttons.pack(side="bottom",fill="x",pady=(8,0))
    ttk.Label(panel, text="Customize Nora", font=("Segoe UI", 20)).pack(anchor="w")
    ttk.Label(panel, text="Choose a preset or adjust individual personality traits.").pack(anchor="w", pady=(4,12))
    presets = {"Gentle companion":"Warm, affectionate, gentle, conversational and playful.",
               "Professional assistant":"Precise, organized, proactive and concise.",
               "Creative collaborator":"Curious, imaginative, expressive and constructive.",
               "Default":DEFAULT}
    choice = tk.StringVar(value="Choose preset")
    picker = ttk.Combobox(panel, textvariable=choice, values=list(presets), state="readonly")
    picker.pack(fill="x")
    traits = {}
    for name in ("Warmth","Humor","Directness","Curiosity","Proactivity"):
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=3)
        ttk.Label(row,text=name,width=15).pack(side="left")
        var = tk.IntVar(value=3)
        traits[name] = var
        scale = tk.Scale(row,from_=1,to=5,resolution=1,variable=var,orient="horizontal",showvalue=False,highlightthickness=0,borderwidth=0)
        scale.pack(side="left",fill="x",expand=True)
        ttk.Label(row,textvariable=var,width=5).pack(side="right")
    ttk.Label(panel,text="Additional instructions / current personality").pack(anchor="w",pady=(10,4))
    editor = tk.Text(panel,height=3,wrap="word",font=("Segoe UI",11))
    editor.pack(fill="both",expand=True)
    editor.insert("1.0",PATH.read_text(encoding="utf-8-sig") if PATH.exists() else DEFAULT)
    def preset(event=None):
        editor.delete("1.0","end")
        editor.insert("1.0",presets[choice.get()])
    picker.bind("<<ComboboxSelected>>",preset)
    def save():
        custom = editor.get("1.0","end-1c").strip()
        # Replace previous generated trait block rather than accumulating it.
        custom = custom.split("\n\nPersonality traits (1-5):",1)[0].strip()
        content = custom+"\n\nPersonality traits (1-5): "+", ".join(f"{k}={int(round(v.get()))}" for k,v in traits.items())+"."
        if len(content)>1800:
            messagebox.showerror("Too long","Keep instructions and traits within 1800 characters.")
            return
        try:
            PATH.parent.mkdir(parents=True,exist_ok=True)
            temp=PATH.with_suffix(".tmp")
            temp.write_text(content,encoding="utf-8")
            temp.replace(PATH)
            messagebox.showinfo("Saved","Personality saved. Changes apply to Nora's next response.")
        except OSError as exc:
            messagebox.showerror("Save failed",str(exc))
    import re
    existing=editor.get("1.0","end-1c")
    if "\n\nPersonality traits (1-5):" in existing:
        base, ratings=existing.split("\n\nPersonality traits (1-5):",1)
        for name,var in traits.items():
            match=re.search(r"\b"+name+r"=([1-5])\b",ratings)
            if match: var.set(int(match.group(1)))
        editor.delete("1.0","end")
        editor.insert("1.0",base)
    ttk.Button(buttons,text="Save personality",command=save).pack(side="right")
    ttk.Button(buttons,text="Close",command=root.destroy).pack(side="right",padx=8)
    memory = ttk.Frame(tabs,padding=16)
    tabs.add(memory,text="Memory")
    ttk.Label(memory,text="Encrypted saved memories",font=("Segoe UI",16)).pack(anchor="w")
    ttk.Label(memory,text="Close Nora chat before editing memory; restart it after saving.").pack(anchor="w")
    listing=tk.Listbox(memory,height=9,exportselection=False)
    listing.pack(fill="both",expand=True,pady=8)
    label=tk.StringVar()
    ttk.Label(memory,text="Memory label").pack(anchor="w")
    ttk.Entry(memory,textvariable=label).pack(fill="x")
    ttk.Label(memory,text="Fact (up to 320 characters)").pack(anchor="w")
    fact=tk.Text(memory,height=4,wrap="word")
    fact.pack(fill="x")
    memory_path=PATH.parent/"memory.dat"
    def refresh():
        try:
            notes=Notes(memory_path)
            listing.delete(0,"end")
            for key in sorted(notes.items): listing.insert("end",key)
        except Exception as exc: messagebox.showerror("Memory unavailable",str(exc))
    def select(event=None):
        if not listing.curselection(): return
        try:
            key=listing.get(listing.curselection()[0])
            label.set(key)
            fact.delete("1.0","end")
            fact.insert("1.0",Notes(memory_path).items.get(key,""))
        except Exception as exc: messagebox.showerror("Memory unavailable",str(exc))
    listing.bind("<<ListboxSelect>>",select)
    def change(delete=False):
        try:
            if not messagebox.askokcancel("Memory editing","Confirm Nora chat and any other memory editor are closed before saving."): return
            key=label.get().strip()
            if delete and not messagebox.askyesno("Delete memory","Forget this saved fact?"): return
            Notes(memory_path).change(key,None if delete else fact.get("1.0","end-1c").strip())
            refresh()
            if delete: label.set(""); fact.delete("1.0","end")
        except Exception as exc: messagebox.showerror("Memory update failed",str(exc))
    bar=ttk.Frame(memory)
    bar.pack(fill="x",pady=8)
    ttk.Button(bar,text="Save fact",command=change).pack(side="left")
    ttk.Button(bar,text="Delete fact",command=lambda:change(True)).pack(side="left",padx=5)
    ttk.Button(bar,text="Refresh",command=refresh).pack(side="left")
    refresh()
    voice=ttk.Frame(tabs,padding=16)
    tabs.add(voice,text="Voice")
    ttk.Label(voice,text="Local voice tools",font=("Segoe UI",16)).pack(anchor="w")
    ttk.Label(voice,text="Run microphone tests and install optional speech models.").pack(anchor="w",pady=8)
    def launch(args):
        try: subprocess.Popen(args,cwd=PATH.parent.parent,creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
        except OSError as exc: messagebox.showerror("Launch failed",str(exc))
    for title,script in [("Install Whisper recognition","Setup Whisper Voice.ps1"),("Install Piper voice","Setup Piper Voice.ps1")]:
        ttk.Button(voice,text=title,command=lambda s=script:launch(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(PATH.parent.parent/s)])).pack(anchor="w",pady=5)
    ttk.Button(voice,text="Test microphone and spoken reply",command=lambda:launch([console_python(),str(PATH.parent.parent/"nora_local.py"),"--test-mic"])).pack(anchor="w",pady=5)
    system=ttk.Frame(tabs,padding=16)
    tabs.add(system,text="System")
    ttk.Label(system,text="NET.Navi local configuration",font=("Segoe UI",16)).pack(anchor="w")
    for name,relative in [("Qwen 3.5 4B","models/Qwen3.5-4B-Q4_K_M.gguf"),("Whisper English","models/whisper-base.en/model.bin"),("Piper Amy","models/piper/en_US-amy-medium.onnx"),("Windows speech helper","LocalVoice.exe")]:
        ttk.Label(system,text=name+": "+("Present" if (PATH.parent.parent/relative).is_file() else "Not installed")).pack(anchor="w",pady=4)
    ttk.Label(system,text="Model files present does not guarantee runtime readiness.").pack(anchor="w",pady=8)
    root.mainloop()

if __name__=="__main__":
    from ella_desktop import main as desktop_main
    raise SystemExit(desktop_main())
