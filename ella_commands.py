"""Bounded, owner-typed desktop commands. Never dispatch model or attachment text."""
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

import local_goals
from history_controls import handle_history_command
from local_history import History
from local_memory import Notes
from recall_evidence import safe_text

@dataclass(frozen=True)
class CommandResult:
    handled: bool
    text: str = ""
    refresh: bool = False
    sensitive: bool = False  # Display locally only; never save, log, speak or feed to model.
    lookup: tuple[str, str] | None = None
    chat_revision: tuple[str, str] | None = None
    legacy_revision: str | None = None

_HELP = """Local commands (typed by you only; output is never sent to the model):
/history list | search TEXT | read N | edit N | delete N | on | off
/legacy-history list | search TEXT | read N | edit N | delete N | backup NAME | restore NAME | on | off | clear
/remember LABEL = FACT | /forget LABEL | /memory
/goal LABEL = GOAL | DONE WHEN; /goal-checkpoint LABEL = REMAINS
/goal-done LABEL = VERIFIED EVIDENCE; /goals; /points
/online | /offline; /web QUERY | /weather CITY, REGION
Use Settings for microphone, personality and notes. Login vault unavailable in this desktop."""
_GOAL_COMMANDS = {"/goal","/goal-checkpoint","/goal-done","/goals","/points"}
_NUM = re.compile(r"[1-9][0-9]{0,2}\Z")

class DesktopCommands:
    def __init__(self, *, base, spaces, is_private, notes_factory=Notes, history_factory=History):
        self.private_dir = Path(base)/"private"
        self.spaces = spaces
        self.is_private = is_private
        self.notes_factory = notes_factory
        self.history_factory = history_factory
        self.online = False

    def _safe(self, value, maximum):
        return (isinstance(value,str) and 0<len(value)<=maximum and
                not any(unicodedata.category(c).startswith("C") for c in value) and
                safe_text(value,self.is_private))

    def execute(self, text, *, active=None, source="typed", attached=False,
                is_busy=lambda:False, confirm=lambda _:False, ask=lambda _:None):
        """Call only for direct owner input. confirm(prompt)->bool, ask(prompt)->str/None.
        lookup result is a deferred request; shell must perform existing local_lookup.run
        asynchronously and show result locally. Never enqueue to model.
        """
        if not isinstance(text,str) or not text.lstrip().startswith("/"):
            return CommandResult(False)
        if source!="typed" or attached:
            return CommandResult(True,"Commands require direct typed input without attachments.")
        if is_busy():
            return CommandResult(True,"Stop or finish the active request first.")
        cmd,_,args=text.strip().partition(" ")
        cmd=cmd.casefold(); args=args.strip()
        try:
            if cmd=="/help" and not args:
                return CommandResult(True,_HELP)
            if cmd=="/history":
                return self._history(args,active,confirm,ask)
            if cmd=="/legacy-history":
                return self._legacy(args,confirm,ask)
            if cmd in {"/remember","/forget","/memory"}:
                notes=self.notes_factory(self.private_dir/"memory.dat")
                if cmd=="/memory" and not args:
                    return CommandResult(True,"Saved labels: "+(", ".join(sorted(notes.items)) or "none"),sensitive=True)
                label,sep,value=args.partition("=")
                label=label.strip(); value=value.strip()
                if cmd=="/remember" and sep and self._safe(label,60) and self._safe(value,320):
                    if not confirm("Save this explicit fact in encrypted global notes?"):
                        return CommandResult(True,"Cancelled.")
                    return CommandResult(True,"Saved." if notes.change(label,value) else "Not saved.")
                if cmd=="/forget" and not sep and self._safe(label,60):
                    if not confirm("Delete this saved fact?"):
                        return CommandResult(True,"Cancelled.")
                    return CommandResult(True,"Deleted." if notes.change(label,None) else "No matching fact.")
                return CommandResult(True,"Use /remember LABEL = FACT, /forget LABEL, or /memory. Do not include secrets.")
            if cmd in _GOAL_COMMANDS:
                if args and not self._safe(args,240):
                    return CommandResult(True,"Use a short, non-sensitive goal and evidence.")
                if cmd not in {"/goals","/points"} and not confirm("Update the local goal tracker based on your typed input?"):
                    return CommandResult(True,"Cancelled.")
                msg=local_goals.handle(cmd+(" "+args if args else ""),self.notes_factory(self.private_dir/"goals.dat"))
                return CommandResult(True,msg,sensitive=True)
            if cmd in {"/online","/offline"} and not args:
                self.online=cmd=="/online"
                return CommandResult(True,"Public lookup enabled on explicit request." if self.online else "Offline: public lookup blocked.")
            if cmd in {"/web","/weather"}:
                if not self.online:
                    return CommandResult(True,"Offline: use /online before a public lookup.")
                if not self._safe(args,240):
                    return CommandResult(True,"Enter a short public query without private details.")
                if not confirm("Send only this public query to the existing lookup provider?"):
                    return CommandResult(True,"Cancelled.")
                return CommandResult(True,"Public lookup requested.",lookup=(cmd[1:],args))
            return CommandResult(True,"Unsupported command in desktop. Type /help.")
        except Exception:
            return CommandResult(True,"Local command could not be verified. No automatic retry was attempted.")

    def _history(self,args,active,confirm,ask):
        if not active:
            return CommandResult(True,"Select a chat first.")
        action,_,arg=args.partition(" "); action=action.casefold();arg=arg.strip()
        enabled,rev,turns=self.spaces.snapshot(active)
        if action in {"on","off"} and not arg:
            want=action=="on"
            if want and not confirm("Encrypt and save future safe completed turns of this chat? Existing unsaved turns will not be imported."):
                return CommandResult(True,"Cancelled.")
            self.spaces.set_enabled(active,want)
            return CommandResult(True,"Chat saving enabled." if want else "Chat recall disabled; saved turns retained until cleared.",refresh=True)
        if not enabled:
            return CommandResult(True,"This chat's recall is disabled.")
        safe=[(i,t) for i,t in enumerate(turns) if all(safe_text(t[k],self.is_private) for k in ("user","assistant"))]
        if action=="search" and self._safe(arg,160):
            hits=[(i,t) for i,t in safe if arg.casefold() in t["user"].casefold() or arg.casefold() in t["assistant"].casefold()][-3:]
        elif action=="list" and not arg:
            hits=safe
        elif action in {"read","edit","delete"} and _NUM.fullmatch(arg):
            idx=int(arg)-1
            hits=[(i,t) for i,t in safe if i==idx]
            if action in {"edit","delete"}:
                if not hits:
                    return CommandResult(True,"Turn not found.")
                i,t=hits[0]
                if action=="edit":
                    if not callable(getattr(self.spaces,"edit_turn",None)): return CommandResult(True,"Per-chat editing is unavailable.")
                    u=ask(f"Replace user text of turn {i+1} (current: {t['user']})")
                    a=ask(f"Replace assistant text of turn {i+1} (current: {t['assistant']})") if u is not None else None
                    if not all(self._safe(v,n) for v,n in [(u,1600),(a,2400)]):
                        return CommandResult(True,"Cancelled or invalid replacement.")
                    if not confirm(f"Replace saved turn {i+1}?"):
                        return CommandResult(True,"Cancelled.")
                    result=self.spaces.edit_turn(active,rev,i,u,a)
                else:
                    if not callable(getattr(self.spaces,"delete_turn",None)): return CommandResult(True,"Per-chat deletion is unavailable.")
                    if not confirm(f"Delete saved turn {i+1}?\nUser: {t['user']}\nAssistant: {t['assistant']}"):
                        return CommandResult(True,"Cancelled.")
                    result=self.spaces.delete_turn(active,rev,i)
                return CommandResult(True,"Saved history updated." if result else "History changed. Review before retrying.",refresh=True)
        else:
            return CommandResult(True,"Use /history list, search TEXT, read N, edit N, delete N, on or off.")
        if not self.spaces.is_current(active,rev):
            return CommandResult(True,"History changed. Review before retrying.",refresh=True)
        msg="Saved conversation excerpts (not verified facts):\n"+"\n".join(f"Turn {i+1}\nUser: {t['user']}\nAssistant: {t['assistant']}" for i,t in hits)
        return CommandResult(True,msg if hits else "No matching saved conversation.",sensitive=True,chat_revision=(active,rev))

    def display_legacy_if_current(self, revision, callback):
        return self.history_factory(self.private_dir/"history.dat").display_if_current(
            self.private_dir/"history-enabled",revision,callback)

    def _legacy(self,args,confirm,ask):
        action=args.casefold()
        store=self.history_factory(self.private_dir/"history.dat")
        consent=self.private_dir/"history-enabled"
        if action in {"on","off","clear"}:
            if not confirm(f"{action.capitalize()} legacy CLI history? Desktop chat spaces are unaffected."):
                return CommandResult(True,"Cancelled.")
            if action=="clear": store.clear()
            else: store.set_recall(consent,action=="on")
            return CommandResult(True,"Legacy history updated.")
        mode=action.split(maxsplit=1)[0] if action else ""
        if mode in {"list","search","read"}:
            enabled,_,token=store.recall_state(consent)
            if not enabled: return CommandResult(True,"Legacy recall disabled. Enable explicitly first, or use the legacy CLI maintenance controls.")
        else: token=None
        lines=[]
        def input_fn(prompt):
            if "Type YES to confirm:" in prompt:
                # Existing helper displays the current turn via output before confirmation.
                return "YES" if confirm("\n".join(lines+[prompt])) else ""
            v=ask(prompt)
            if v is None: raise EOFError()
            return v
        handle_history_command("/history "+args,store,self.private_dir,self.is_private,
                               input_fn=input_fn,output_fn=lines.append)
        # Edit/delete helpers include old turns in their preview; never redisplay that content after mutation.
        if mode in {"edit","delete"} and lines: lines=lines[-1:]
        return CommandResult(True,"\n".join(lines),sensitive=True,legacy_revision=token)
