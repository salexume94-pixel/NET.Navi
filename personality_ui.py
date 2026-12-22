"""Local personality settings GUI using standard Windows Python Tk."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

PATH = Path(__file__).resolve().parent / "private" / "personality.txt"
DEFAULT = "Warm, gentle, conversational, and accurate. Adapt response length to my question."

def main():
    root = tk.Tk()
    root.title("NET.Navi | Personality settings")
    root.geometry("650x550")
    root.minsize(520, 460)
    panel = ttk.Frame(root, padding=20)
    panel.pack(fill="both", expand=True)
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
        ttk.Scale(row,from_=1,to=5,variable=var,orient="horizontal").pack(side="left",fill="x",expand=True)
    ttk.Label(panel,text="Additional instructions / current personality").pack(anchor="w",pady=(10,4))
    editor = tk.Text(panel,height=6,wrap="word",font=("Segoe UI",11))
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
        content = custom+"\n\nPersonality traits (1-5): "+", ".join(f"{k}={v.get()}" for k,v in traits.items())+"."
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
    buttons=ttk.Frame(panel)
    buttons.pack(fill="x",pady=(12,0))
    ttk.Button(buttons,text="Save personality",command=save).pack(side="right")
    ttk.Button(buttons,text="Close",command=root.destroy).pack(side="right",padx=8)
    root.mainloop()

if __name__=="__main__":
    main()
