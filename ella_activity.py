"""Local metadata-only activity and user-created one-shot reminders.

Due state is durable, so catch-up cannot fire a second event. No scheduler runs
when this application is closed and no reminder invokes a model or tool.
"""
from __future__ import annotations
from datetime import datetime, timezone
import json
import re
import uuid
from pathlib import Path
from local_history import _locked, _atomic_write
from local_memory import dpapi
from chat_spaces import SECRET
from recall_evidence import safe_text

MAX_EVENTS = 500
MAX_TASKS = 128
MAX_BLOB = 2 * 1024 * 1024
ID = re.compile(r"[0-9a-f]{32}\Z")
EVENTS = {
    'app': {'opened','closed','failed'},
    'chat': {'requested','completed','cancelled','failed'},
    'approval': {'requested','approved','denied','cancelled','failed'},
    'task': {'requested','completed','cancelled','failed','approved','denied'},
    'lookup': {'requested','completed','cancelled','failed'},
    'voice': {'opened','closed','requested','completed','cancelled','failed'},
    'inbox': {'opened','closed','requested','completed','cancelled','failed'},
    'attachment': {'requested','completed','cancelled','failed','approved','denied'},
    'reminder': {'created','edited','due','completed','cancelled'},
}
STATES = {'scheduled','due','completed','cancelled'}

class ActivityError(RuntimeError):
    pass

def _id():
    return uuid.uuid4().hex

def _when(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Include a date, time and explicit UTC offset, e.g. 2026-12-24T09:00:00-05:00.')
    return value.isoformat(timespec='seconds')

def _utc(value):
    return datetime.fromisoformat(_when(value)).astimezone(timezone.utc)

_LONG_DIGITS = re.compile(r"(?<!\d)\d{8,}(?!\d)")
_PRIVATE_ID = re.compile(r"(?i)\b(?:social security|ssn)\b|(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_HIDDEN_TITLE = "Private reminder label (hidden)"

def _stored_title(value):
    # Validate old records structurally without destroying the rest of a
    # recoverable ledger solely because screening became more conservative.
    if (not isinstance(value,str) or not value.strip() or len(value)>120 or
            any(ord(c)<32 for c in value)):
        raise ValueError("Invalid reminder label")
    value.encode("utf-8","strict")
    return value.strip()

def _title(value):
    value=_stored_title(value)
    if not safe_text(value,lambda text:bool(SECRET.search(text) or _LONG_DIGITS.search(text) or _PRIVATE_ID.search(text))):
        raise ValueError("Use a short non-sensitive reminder label; do not enter credentials or account numbers.")
    return value

def _visible_title(value):
    try:return _title(value)
    except ValueError:return _HIDDEN_TITLE

class ActivityStore:
    def __init__(self, base_dir, protect=None, unprotect=None, clock=None):
        self.path = Path(base_dir)/'activity_v1.dpapi'
        if (protect is None)!=(unprotect is None):
            raise TypeError('Both cryptographic callbacks required')
        self.protect = protect or (lambda b: dpapi(b, True))
        self.unprotect = unprotect or (lambda b: dpapi(b, False))
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _now(self):
        return _when(self.clock())

    def _read(self):
        try:
            with self.path.open('rb') as stream:
                raw = stream.read(MAX_BLOB+1)
        except FileNotFoundError:
            return {'version':1,'events':[],'tasks':{}}
        try:
            if not 0<len(raw)<=MAX_BLOB: raise ValueError()
            plain = self.unprotect(raw)
            if not isinstance(plain,bytes) or not 0<len(plain)<=MAX_BLOB: raise ValueError()
            d=json.loads(plain)
            if type(d) is not dict or set(d)!={'version','events','tasks'} or type(d['version']) is not int or d['version']!=1: raise ValueError()
            if type(d['events']) is not list or len(d['events'])>MAX_EVENTS or type(d['tasks']) is not dict or len(d['tasks'])>MAX_TASKS: raise ValueError()
            for e in d['events']:
                if type(e) is not dict or set(e)!={'id','kind','status','at','ref'} or not ID.fullmatch(e['id']) or e['status'] not in EVENTS[e['kind']]: raise ValueError()
                if e['ref'] is not None and not ID.fullmatch(e['ref']): raise ValueError()
                _utc(e['at'])
            for i,t in d['tasks'].items():
                if not ID.fullmatch(i) or type(t) is not dict or set(t)!={'title','due','state','updated'} or t['state'] not in STATES: raise ValueError()
                _stored_title(t['title']); _utc(t['due']); _utc(t['updated'])
            return d
        except Exception:
            raise ActivityError('Encrypted activity could not be opened; nothing was changed.') from None

    def _write(self,d):
        try:
            blob=self.protect(json.dumps(d,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
            if not isinstance(blob,bytes) or not 0<len(blob)<=MAX_BLOB: raise ValueError()
            _atomic_write(self.path,blob)
        except Exception:
            raise ActivityError('Encrypted activity could not be saved.') from None

    def _event(self,d,kind,status,ref=None,at=None):
        if kind not in EVENTS or status not in EVENTS[kind] or (ref is not None and (not isinstance(ref,str) or not ID.fullmatch(ref))):
            raise ValueError('Unsupported activity metadata')
        event=dict(id=_id(),kind=kind,status=status,at=at or self._now(),ref=ref)
        d['events'].append(event)
        d['events']=d['events'][-MAX_EVENTS:]
        return event['id']

    def record(self,kind,status,*,ref=None):
        """Persist only a predefined observed action/status, never its content."""
        if kind=='reminder':
            raise ValueError('Reminder events come only from the reminder lifecycle')
        with _locked(self.path):
            d=self._read()
            i=self._event(d,kind,status,ref)
            self._write(d)
            return i

    def snapshot(self):
        with _locked(self.path):
            d=self._read()
            return ([dict(id=i,**{**t,'title':_visible_title(t['title'])}) for i,t in sorted(d['tasks'].items(),key=lambda p:_utc(p[1]['due']))],
                    list(reversed(d['events'])))

    def create(self,title,due):
        title,due=_title(title),_when(due)
        with _locked(self.path):
            d=self._read()
            if len(d['tasks'])>=MAX_TASKS:
                raise ActivityError('Reminder limit reached; remove completed or cancelled reminders first.')
            i=_id(); now=self._now()
            d['tasks'][i]=dict(title=title,due=due,state='scheduled',updated=now)
            self._event(d,'reminder','created',i,now); self._write(d)
            return i

    def _task(self,d,i):
        if i not in d['tasks']: raise ActivityError('Reminder no longer exists.')
        return d['tasks'][i]

    def edit(self,i,title,due):
        title,due=_title(title),_when(due)
        with _locked(self.path):
            d=self._read(); t=self._task(d,i)
            if t['state'] not in {'scheduled','due'}: raise ActivityError('Only active reminders can be edited.')
            # Editing title or offset alone does not re-fire an already due reminder.
            if _utc(t['due'])!=_utc(due): t['state']='scheduled'
            t.update(title=title,due=due,updated=self._now())
            self._event(d,'reminder','edited',i,t['updated']); self._write(d)

    def _finish(self,i,state):
        with _locked(self.path):
            d=self._read(); t=self._task(d,i)
            if t['state']==state: return False
            if t['state'] not in {'scheduled','due'}: raise ActivityError('Reminder has already ended.')
            t.update(state=state,updated=self._now())
            self._event(d,'reminder',state,i,t['updated']); self._write(d); return True

    def complete(self,i):
        return self._finish(i,'completed')

    def cancel(self,i):
        return self._finish(i,'cancelled')

    def remove_finished(self,i):
        """Explicitly remove only the label of a terminal reminder."""
        with _locked(self.path):
            d=self._read(); t=self._task(d,i)
            if t['state'] not in {'completed','cancelled'}: raise ActivityError('Finish or cancel before removing.')
            del d['tasks'][i]; self._write(d)

    def poll_due(self):
        """Return newly due reminder IDs; persist before returning notification.

        If closing after commit but before notifying, the durable Due row remains
        visible after restart. A previously fired event is never fired again.
        """
        with _locked(self.path):
            d=self._read(); now=self._now(); due=[]
            for i,t in d['tasks'].items():
                if t['state']=='scheduled' and _utc(t['due'])<=_utc(now):
                    t.update(state='due',updated=now)
                    self._event(d,'reminder','due',i,now)
                    due.append(i)
            if due: self._write(d)
            return due

def build_activity(parent, store, on_status):
    """Build the local Activity panel; host may call frame.refresh()."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    frame=ttk.Frame(parent,padding=12)
    ttk.Label(frame,text='Activity & scheduled reminders',font=('Segoe UI',16,'bold')).pack(anchor='w')
    ttk.Label(frame,text='Reminders are checked while Ella is open. Missed ones appear as Due when reopened. No unattended task execution.',wraplength=580).pack(anchor='w',pady=(4,10))
    title=tk.StringVar()
    date=tk.StringVar(value=datetime.now().astimezone().isoformat(timespec='minutes'))
    form=ttk.Frame(frame); form.pack(fill='x')
    ttk.Label(form,text='Reminder label').grid(row=0,column=0,sticky='w')
    ttk.Entry(form,textvariable=title).grid(row=0,column=1,sticky='ew',padx=6,pady=2)
    ttk.Label(form,text='Date/time with offset').grid(row=1,column=0,sticky='w')
    ttk.Entry(form,textvariable=date).grid(row=1,column=1,sticky='ew',padx=6,pady=2)
    form.columnconfigure(1,weight=1)
    ttk.Label(frame,text='Example: 2026-12-24T09:00:00-05:00 (fixed offset; enter the offset for that date).',wraplength=580).pack(anchor='w')
    reminders=ttk.Treeview(frame,columns=('state','due','title'),show='headings',height=7,selectmode='browse')
    for col,label,width in [('state','Status',95),('due','Scheduled time',200),('title','Reminder',240)]:
        reminders.heading(col,text=label); reminders.column(col,width=width,minwidth=60)
    reminders.pack(fill='both',expand=True,pady=6)
    events=ttk.Treeview(frame,columns=('time','kind','status'),show='headings',height=7)
    for col,label,width in [('time','Time',200),('kind','Activity',120),('status','Result',120)]:
        events.heading(col,text=label); events.column(col,width=width,minwidth=60)
    def refresh():
        try:
            tasks, rows=store.snapshot()
            selected=reminders.selection()
            reminders.delete(*reminders.get_children())
            for t in tasks: reminders.insert('', 'end',iid=t['id'],values=(t['state'],t['due'],t['title']))
            if selected and reminders.exists(selected[0]): reminders.selection_set(selected[0])
            events.delete(*events.get_children())
            for e in rows: events.insert('', 'end',iid=e['id'],values=(e['at'],e['kind'],e['status']))
        except (ActivityError,OSError,TimeoutError): on_status('Activity storage unavailable; nothing changed.')
    def selection():
        selected=reminders.selection()
        if not selected: raise ActivityError('Select a reminder first.')
        return selected[0]
    def chosen(_=None):
        if reminders.selection():
            row=reminders.item(selection(),'values')
            title.set(row[2]); date.set(row[1])
    reminders.bind('<<TreeviewSelect>>',chosen)
    def invoke(action, notice):
        try:
            action(); refresh(); on_status(notice)
        except (ActivityError,ValueError,OSError,TimeoutError): on_status('Reminder action failed; check the label, explicit date/time offset, or selected status.')
    buttons=ttk.Frame(frame); buttons.pack(fill='x')
    for label,action,notice in [
        ('Create',lambda:store.create(title.get(),date.get()),'Reminder created.'),
        ('Save edit',lambda:store.edit(selection(),title.get(),date.get()),'Reminder updated.'),
        ('Mark done',lambda:store.complete(selection()),'Reminder completed.'),
        ('Cancel',lambda:store.cancel(selection()),'Reminder cancelled.'),
        ('Remove finished',lambda:store.remove_finished(selection()) if messagebox.askyesno('Remove reminder','Remove its saved label?',parent=frame) else None,'Reminder list updated.')]:
        ttk.Button(buttons,text=label,command=lambda a=action,n=notice:invoke(a,n)).pack(side='left',padx=(0,4))
    ttk.Label(frame,text='Recent verified activity (last 500 events; no chat or task content)').pack(anchor='w',pady=(10,2))
    events.pack(fill='both',expand=True)
    frame.refresh=refresh
    refresh()
    return frame
