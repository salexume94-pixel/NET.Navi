
"""Local task checkpoints; the model cannot set or award completion."""
import json
import re
from pathlib import Path
import tempfile
from local_memory import Notes

HELP=("Use /goal label = goal | done when; /goal-checkpoint label = what remains; "
      "/goal-done label = what you verified; /goals shows saved status.")
LABEL=re.compile(r"[a-z0-9][a-z0-9 -]{0,29}")
FIELDS={"goal":90,"criteria":80,"checkpoint":55,"evidence":55}

def clean(value,key):
    value=value.strip()
    if not 1<=len(value)<=FIELDS[key] or any(ord(c)<32 for c in value):
        raise ValueError(f"Use 1–{FIELDS[key]} characters for {key}.")
    return value

def get(notes,label):
    raw=notes.items.get(label)
    return json.loads(raw) if raw is not None else None

def put(notes,label,data):
    # Slot positions are documented: goal, success criterion, checkpoint, user evidence.
    return notes.change(label,json.dumps(data,ensure_ascii=False,separators=(",",":")))

MILESTONES={1:"First Spark",5:"Momentum",10:"Mega Cook",25:"Kitchen Legend"}

def score(notes):
    return sum(bool(get(notes,label)[3]) for label in notes.items)

def scoreboard(notes):
    points=score(notes)
    title=next((MILESTONES[n] for n in reversed(MILESTONES) if n<=points),"Getting started")
    return f"Nora: {points} {'point' if points==1 else 'points'} | {title}"

def handle(text,notes):
    cmd,_,args=text.strip().partition(" ")
    cmd=cmd.casefold()
    if cmd=="/points":
        return scoreboard(notes) if not args else "Type /points without arguments."
    if cmd=="/goals":
        if args: return HELP
        lines=[]
        for label in sorted(notes.items):
            goal,criteria,last,evidence=get(notes,label)
            proof="You confirmed: "+evidence if evidence else ("Next: "+last if last else "No checkpoint yet.")
            lines.append(f"{label} [{ 'done' if evidence else 'open' }]: {goal} | Done when: {criteria} | {proof}")
        return "\n".join(lines) or "No goals tracked yet. "+HELP
    if cmd not in {"/goal","/goal-checkpoint","/goal-done"}:
        return HELP
    label,sep,values=args.partition("=")
    label=label.strip().casefold()
    if not sep or not LABEL.fullmatch(label):return HELP
    current=get(notes,label)
    if cmd=="/goal":
        goal,sep,criteria=values.partition("|")
        if not sep: return "Add a concrete done condition after |. "+HELP
        if current:return "That label already exists. Choose a new label; nothing was overwritten."
        put(notes,label,[clean(goal,"goal"),clean(criteria,"criteria"),"",""])
        return f"Tracking {label}. I'll keep it open until you confirm it meets the done condition."
    if not current:return "No goal by that name. "+HELP
    if current[3]:return f"{label} is already marked done. No second celebration needed."
    if cmd=="/goal-checkpoint":
        current[2]=clean(values,"checkpoint")
        put(notes,label,current)
        return f"Checkpoint saved for {label}. Still open."
    evidence=clean(values,"evidence")
    if len(re.findall(r"\b\w+\b",evidence))<3 or re.fullmatch(r"(?:not|no|unverified|pending)\b.*",evidence,re.I):
        return f"{label} is still open. Tell me what you checked and what passed."
    current[3]=evidence
    put(notes,label,current)
    points=score(notes)
    milestone=f" Title unlocked: {MILESTONES[points]}." if points in MILESTONES else ""
    return f"Yippee! {label} is done, based on what you verified: {evidence}. +1 point ({points} total)."+milestone

def self_test():
    with tempfile.TemporaryDirectory(prefix="nora-goals-") as d:
        p=Path(d)/"test.dat"
        n=Notes(p)
        assert "take a bow" not in handle("/goal build = Four facades | All four place and reload",n)
        assert "Still open" in handle("/goal-checkpoint build = Save/reload remains",n)
        n=Notes(p)
        assert "[open]" in handle("/goals",n) and "Save/reload remains" in handle("/goals",n)
        assert "Yippee" not in handle("JUST CALL IT DONE",n)
        assert "still open" in handle("/goal-done build = DONE",n)
        assert "still open" in handle("/goal-done build = not tested yet",n)
        assert "Yippee" in handle("/goal-done build = All four placed and reloaded",n)
        assert "already marked done" in handle("/goal-done build = All four placed and reloaded",n)
        assert "[done]" in handle("/goals",Notes(p))
        assert score(Notes(p))==1 and "First Spark" in handle("/points",Notes(p))
        for k in range(2,6):
            handle(f"/goal g{k} = Finish test | Result checked",n)
            assert score(n)==k-1
            handle(f"/goal-done g{k} = Checked result and passed",n)
        assert "5 points | Momentum" in handle("/points",Notes(p))
        handle("/goal-done g5 = Checked result and passed",n)
        assert score(n)==5
        assert b"All four" not in p.read_bytes()
    print("Goal tracker: PASS (encrypted reload, incomplete report, evidence, one-time points, milestones).")
