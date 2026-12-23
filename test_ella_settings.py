"""Synthetic UI callback tests. Never opens the actual installed data or a mic."""
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import ella_settings as real

class Var:
    def __init__(self,parent=None,value=None): self.value=value
    def set(self,value): self.value=value
    def get(self): return self.value

class Widget:
    def __init__(self,parent=None,**kw):
        self.parent=parent; self.options=kw
        self.children=[]; self.bindings={}; self.visible=False
        self.value=""; self.values=[]; self.selection=()
        if parent is not None: parent.children.append(self)
    def pack(self,**kw): self.visible=True
    def pack_forget(self): self.visible=False
    def configure(self,**kw): self.options.update(kw)
    def bind(self,name,callback): self.bindings[name]=callback
    def yview(self,*args): pass
    def set(self,*args): pass
    def winfo_children(self): return list(self.children)
    def destroy(self):
        if self.parent: self.parent.children.remove(self)
    def invoke(self):
        if self.options.get("state") != "disabled":
            return self.options["command"]()

class Text(Widget):
    def delete(self,*args): self.value=""
    def insert(self,index,value): self.value=value
    def get(self,*args): return self.value

class Listbox(Widget):
    def delete(self,*args): self.values=[]; self.selection=()
    def insert(self,index,value): self.values.append(value)
    def curselection(self): return self.selection
    def get(self,index): return self.values[index]
    def select(self,index):
        self.selection=(index,)
        self.bindings["<<ListboxSelect>>"](None)

class Scale(Widget): pass
class Entry(Widget): pass
class Button(Widget): pass
class Label(Widget): pass
class Frame(Widget): pass
class Scrollbar(Widget): pass
class Combobox(Widget):
    def select(self,value):
        self.options["textvariable"].set(value)
        self.bindings["<<ComboboxSelected>>"](None)

class Dialog:
    def __init__(self):
        self.confirm=True; self.requests=[]; self.errors=[]
    def askyesno(self,title,text,**kw):
        self.requests.append((title,text))
        return self.confirm
    def showerror(self,title,text,**kw): self.errors.append((title,text))
    def showinfo(self,*a,**kw): pass

def fake_module(dialog):
    tk = types.ModuleType("tkinter")
    for cls in (Widget, Text,Listbox,Scale,Entry,Button,Label,Frame,Scrollbar):
        setattr(tk,cls.__name__,cls)
    tk.StringVar=tk.IntVar=Var
    tk.ttk=types.SimpleNamespace(Combobox=Combobox)
    tk.messagebox=dialog
    spec=importlib.util.spec_from_file_location("fixture_ui",Path(real.__file__))
    module=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{"tkinter":tk}):
        spec.loader.exec_module(module)
    return module

def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)

def button(widget,text):
    return next(w for w in walk(widget) if isinstance(w,Button) and w.options.get("text")==text)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.status=[]; self.actions=[]; self.note_calls=[]
        self.items={"goal":"Existing fixture goal."}
        self.busy=False
        self.dialog=Dialog()
        self.ui=fake_module(self.dialog)
        self.owner=Frame()
    def factory(self,path):
        self.assertEqual(path,self.path/"private"/"memory.dat")
        self.note_calls.append(("open",path))
        previous=self
        class Notes:
            @property
            def items(self):
                previous.note_calls.append(("items",))
                return dict(previous.items)
            def change(self,key,value):
                previous.note_calls.append(("change",key,value))
                if value is None:
                    return previous.items.pop(key,None) is not None
                previous.items[key.casefold()]=value
                return True
        return Notes()
    def build(self,action=True):
        return self.ui.build_settings(self.owner,base=self.path,notes_factory=self.factory,
                      on_status=self.status.append,on_action=self.actions.append if action else None,
                      is_busy=lambda:self.busy)

    def test_import_and_open_does_not_write_or_access_notes_or_voice(self):
        self.assertFalse((self.path/"private").exists())
        pane=self.build()
        self.assertFalse((self.path/"private").exists())
        self.assertEqual(self.note_calls,[]); self.assertEqual(self.actions,[])
        self.assertEqual(pane._active,"Personality")

    def test_personality_preset_all_sliders_save_reload_exact_legacy_path(self):
        pane=self.build()
        page=pane._pages["Personality"]
        picker=next(w for w in walk(page) if isinstance(w,Combobox))
        picker.select("Creative collaborator")
        editor=next(w for w in walk(page) if isinstance(w,Text))
        self.assertEqual(editor.value,real.PRESETS["Creative collaborator"])
        editor.insert("1.0","Line one.\nLine two.")
        vals=[5,1,4,2,3]
        sliders=[w.options["variable"] for w in walk(page) if isinstance(w,Scale)]
        for var,value in zip(sliders,vals): var.set(value)
        button(page,"Save personality").invoke()
        path=self.path/"private"/"personality.txt"
        text=path.read_text(encoding="utf-8")
        self.assertEqual(text,real.encode_personality("Line one.\nLine two.",dict(zip(real.TRAITS,vals))))
        self.assertEqual(self.note_calls,[])
        for var in sliders: var.set(1)
        editor.insert("1.0","Discarded change.")
        button(page,"Reload saved").invoke()
        self.assertEqual(editor.value,"Line one.\nLine two.")
        self.assertEqual([v.get() for v in sliders],vals)

    def test_long_personality_rejected_and_old_file_preserved(self):
        store=real.PersonalityStore(self.path)
        ratings=dict.fromkeys(real.TRAITS,3)
        store.save("Keep this",ratings)
        initial=store.path.read_bytes()
        pane=self.build(); page=pane._pages["Personality"]
        editor=next(w for w in walk(page) if isinstance(w,Text))
        editor.insert("1.0","x"*1801)
        button(page,"Save personality").invoke()
        self.assertEqual(store.path.read_bytes(),initial)
        self.assertEqual(self.dialog.errors[-1][0],"Personality save failed")

    def test_legacy_bom_trait_block_read_and_replaced_not_accumulated(self):
        store=real.PersonalityStore(self.path)
        store.path.parent.mkdir()
        old="Legacy multi-line.\nKeep this."+real.TRAIT_MARKER+" Warmth=5, Humor=4, Directness=2, Curiosity=1, Proactivity=3."
        store.path.write_text(old,encoding="utf-8-sig")
        base,ratings=store.load()
        self.assertEqual(base,"Legacy multi-line.\nKeep this.")
        self.assertEqual([ratings[x] for x in real.TRAITS],[5,4,2,1,3])
        store.save(old,ratings)
        self.assertEqual(store.path.read_text().count(real.TRAIT_MARKER),1)

    def test_memory_select_save_refresh_delete_with_confirmation_busy_gate(self):
        pane=self.build(); pane.show("Memory")
        page=pane._pages["Memory"]
        listing=next(w for w in walk(page) if isinstance(w,Listbox))
        fact=next(w for w in walk(page) if isinstance(w,Text))
        listing.select(0)
        self.assertEqual(fact.value,"Existing fixture goal.")
        fact.insert("1.0","Updated fixture goal.")
        self.dialog.confirm=False
        button(page,"Save fact").invoke()
        self.assertEqual(self.items["goal"],"Existing fixture goal.")
        self.dialog.confirm=True; self.busy=True
        button(page,"Save fact").invoke()
        self.assertEqual(self.items["goal"],"Existing fixture goal.")
        self.busy=False
        button(page,"Save fact").invoke()
        self.assertEqual(self.items["goal"],"Updated fixture goal.")
        self.assertIn("goal",listing.values)
        button(page,"Delete fact").invoke()
        self.assertEqual(self.items,{})
        self.assertEqual(fact.value,"")
        self.assertIn(("change","goal",None),self.note_calls)
        self.assertEqual(self.actions,[])
        self.assertFalse((self.path/"private"/"memory.dat").exists()) # fake store only

    def test_voice_requires_confirmation_and_idle_and_never_runs_at_open(self):
        pane=self.build(); pane.show("Voice")
        page=pane._pages["Voice"]
        self.assertEqual(self.actions,[])
        self.dialog.confirm=False
        button(page,"Install Whisper recognition").invoke()
        self.assertEqual(self.actions,[])
        self.dialog.confirm=True
        self.busy=True
        button(page,"Install Piper voice").invoke()
        self.assertEqual(self.actions,[])
        self.busy=False
        for title in ("Install Whisper recognition","Install Piper voice","Test microphone recognition"):
            button(page,title).invoke()
        self.assertEqual(self.actions,["install_whisper","install_piper","test_microphone"])
        self.assertEqual(self.note_calls,[])
        self.assertTrue(any("microphone" in text for title,text in self.dialog.requests))

    def test_unconnected_voice_not_dummy_success_and_system_presence_only(self):
        pane=self.build(action=False); pane.show("Voice")
        page=pane._pages["Voice"]
        for title in ("Install Whisper recognition","Install Piper voice","Test microphone recognition"):
            self.assertEqual(button(page,title).options["state"],"disabled")
            button(page,title).invoke()
        self.assertEqual(self.actions,[])
        self.assertFalse((self.path/"models").exists())
        model=self.path/"models"/"whisper-base.en"/"model.bin"
        model.parent.mkdir(parents=True); model.write_bytes(b"synthetic presence")
        pane.show("System")
        page=pane._pages["System"]
        present=dict(real.component_presence(self.path))
        self.assertTrue(present["Whisper English"]); self.assertFalse(present["Qwen 3.5 4B"])
        self.assertIn("readiness unverified",self.status[-1])
        model.unlink()
        button(page,"Refresh file presence").invoke()
        self.assertFalse(dict(real.component_presence(self.path))["Whisper English"])

if __name__=="__main__":
    unittest.main(verbosity=2)
