"""Local-only approval ledger for explicit owner-selected bounded text reads.

The model is never given this supervisor or its methods. Grants are permission to
read one exact file identity, not to send its content or approve other actions.
"""
from dataclasses import dataclass
from pathlib import Path
import json, os, stat, time, uuid, re
from local_history import _locked, _atomic_write
from local_memory import dpapi
from recall_evidence import safe_text

ACTION = 'read_text_attachment'
MAX_BYTES = 3500
MAX_LEDGER = 128
MAX_BLOB = 512*1024
MAX_EXPIRY = {'once':300, 'conversation':86400, 'standing':604800, 'deny':300}
SECRET = re.compile(r'(?i)\b(?:password|passphrase|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|secret[_ -]?key|private[_ -]?key|recovery[_ -]?phrase|seed[_ -]?phrase|credentials?|login|verification[_ -]?code)\b|-----BEGIN [^-\r\n]*PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,})\b')
BAD_PATH = re.compile(r'(?i)(?:credential|password|secret|token|wallet|keyring|\.ssh|\.aws|\.codex|\bprivate\b|\.env|cookies?)')
ID = re.compile(r'[0-9a-f]{32}\Z')
class PermissionErrorLocal(RuntimeError): pass

@dataclass(frozen=True)
class ActionRequest:
    request_id:str
    action:str
    path:str
    chat_id:str
    size:int
    identity:tuple

@dataclass(frozen=True)
class ActionReceipt:
    request_id:str
    grant_id:str|None
    action:str
    status:str
    reason:str
    path:str
    bytes_read:int=0
    text:str|None=None

def _identity(st, *, windows=None):
    # CPython 3.12+ exposes Windows creation time separately; st_ctime_ns
    # is deprecated there and can differ between lstat and fstat for the
    # same file. Keep all other exact identity fields, and version the
    # Windows tuple so legacy ctime grants cannot inherit the new semantics.
    windows = os.name == 'nt' if windows is None else windows
    fields = ('st_dev','st_ino','st_size','st_mtime_ns',
              'st_birthtime_ns' if windows else 'st_ctime_ns')
    try:
        values=tuple(getattr(st,name) for name in fields)
    except AttributeError:
        raise PermissionErrorLocal('File identity unavailable; read refused') from None
    if any(type(v)!=int for v in values) or values[0]<0 or values[1]<=0 or values[2]<0:
        raise PermissionErrorLocal('File identity unavailable; read refused')
    if windows:
        if values[4]<=0: raise PermissionErrorLocal('File creation time unavailable; read refused')
        return values+(2,)
    return values
def _reparse(st):
    return bool(getattr(st,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))
def _checked_path(name):
    p=Path(name)
    if not p.is_absolute() or '..' in p.parts or str(p).startswith(('\\\\','//')): raise PermissionErrorLocal('Local absolute file required')
    if p.suffix.lower() not in {'.txt','.md','.csv','.json','.log'} or BAD_PATH.search(str(p)): raise PermissionErrorLocal('Unsupported or private file path')
    # Reject links, junctions and special files at every existing component.
    for part in (p,*p.parents):
        st=part.lstat()
        if stat.S_ISLNK(st.st_mode) or _reparse(st): raise PermissionErrorLocal('Linked/reparse path refused')
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_size>MAX_BYTES or st.st_size<=0: raise PermissionErrorLocal('Unsupported or oversized file')
    return str(p.resolve(strict=True)),_identity(st)

class PermissionSupervisor:
    def __init__(self,base_dir,protect=None,unprotect=None,private_turn=None):
        if (protect is None)!=(unprotect is None): raise TypeError('Both encryption callbacks required')
        self.path=Path(base_dir)/'ella_permissions_v1.dpapi'
        self.protect=protect or (lambda x:dpapi(x,True))
        self.unprotect=unprotect or (lambda x:dpapi(x,False))
        self.private=private_turn or (lambda x:bool(SECRET.search(x)))
        self.pending={}
    def _read(self):
        try:
            with self.path.open('rb') as f: blob=f.read(MAX_BLOB+1)
        except FileNotFoundError:return {'version':1,'grants':[]}
        try:
            if not blob or len(blob)>MAX_BLOB:raise ValueError()
            data=json.loads(self.unprotect(blob))
            if type(data)!=dict or set(data)!={'version','grants'} or type(data['version'])!=int or data['version']!=1 or type(data['grants'])!=list or len(data['grants'])>MAX_LEDGER:raise ValueError()
            seen=set()
            for g in data['grants']:
                if type(g)!=dict or set(g)!={'grant_id','request_id','action','path','identity','chat_id','scope','expires','state'}:raise ValueError()
                if not all(isinstance(g[k],str) for k in ('grant_id','request_id','action','path','chat_id','scope','state')) or not ID.fullmatch(g['grant_id']) or not ID.fullmatch(g['request_id']) or g['grant_id'] in seen:raise ValueError()
                if g['action']!=ACTION or g['scope'] not in MAX_EXPIRY or g['state'] not in ('active','consumed','revoked','denied') or not ID.fullmatch(g['chat_id']):raise ValueError()
                if type(g['identity'])!=list or len(g['identity']) not in (5,6) or any(type(v)!=int for v in g['identity']):raise ValueError()
                if len(g['identity'])==6 and g['identity'][-1]!=2:raise ValueError()
                if type(g['expires']) not in (int,float) or not 0<g['expires']<1e11:raise ValueError()
                seen.add(g['grant_id'])
            return data
        except Exception:raise PermissionErrorLocal('Approval ledger unreadable; no access granted') from None
    def _write(self,data):
        blob=self.protect(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
        if not isinstance(blob,bytes) or not blob or len(blob)>MAX_BLOB:raise PermissionErrorLocal('Approval ledger full')
        _atomic_write(self.path,blob)
    def propose_read(self,path,chat_id):
        if not isinstance(chat_id,str) or not ID.fullmatch(chat_id):raise PermissionErrorLocal('Valid conversation required')
        canonical,identity=_checked_path(path)
        r=ActionRequest(uuid.uuid4().hex,ACTION,canonical,chat_id,identity[2],identity)
        # Bound outstanding in-process requests, discard abandoned proposals.
        if len(self.pending)>=64:self.pending.clear()
        self.pending[r.request_id]=r
        return r
    def _request(self,r):
        if type(r)!=ActionRequest or self.pending.get(r.request_id)!=r or r.action!=ACTION:raise PermissionErrorLocal('Unknown or completed request')
    def _matches(self,g,r):
        return (g['state']=='active' and g['expires']>time.time() and
                g['action']==r.action and g['path']==r.path and tuple(g['identity'])==r.identity and
                (g['scope']=='standing' or g['chat_id']==r.chat_id) and
                (g['scope']!='once' or g['request_id']==r.request_id))
    def matching_grants(self,r):
        self._request(r)
        with _locked(self.path):
            d=self._read()
            if any(g['request_id']==r.request_id and g['state']=='denied' for g in d['grants']):return []
            return [dict(g) for g in d['grants'] if self._matches(g,r)]
    def decide(self,r,scope,expires_seconds=None):
        self._request(r)
        if scope not in MAX_EXPIRY:raise PermissionErrorLocal('Unknown permission scope')
        ttl=MAX_EXPIRY[scope] if expires_seconds is None else expires_seconds
        if type(ttl)!=int or not 0<ttl<=MAX_EXPIRY[scope]:raise PermissionErrorLocal('Invalid permission expiry')
        with _locked(self.path):
            d=self._read()
            if any(g['request_id']==r.request_id for g in d['grants']):raise PermissionErrorLocal('Request already decided')
            # Explicitly expired/terminal receipts can be discarded to bound ledger.
            if len(d['grants'])>=MAX_LEDGER:
                d['grants']=[g for g in d['grants'] if g['state']=='active' and g['expires']>time.time()]
                if len(d['grants'])>=MAX_LEDGER:raise PermissionErrorLocal('Approval ledger full; revoke a grant')
            canonical,identity=_checked_path(r.path)
            if canonical!=r.path or identity!=r.identity:raise PermissionErrorLocal('File changed; select it again')
            g=dict(grant_id=uuid.uuid4().hex,request_id=r.request_id,action=r.action,path=r.path,
                   identity=list(r.identity),chat_id=r.chat_id,scope=scope,expires=time.time()+ttl,
                   state='denied' if scope=='deny' else 'active')
            d['grants'].append(g);self._write(d)
            if scope=='deny':self.pending.pop(r.request_id,None)
            return dict(g)
    def list_grants(self):
        with _locked(self.path):
            rows=self._read()['grants']
            return [dict(g,state='expired' if g['state']=='active' and g['expires']<=time.time() else g['state']) for g in rows]
    def revoke(self,grant_id):
        with _locked(self.path):
            d=self._read()
            for g in d['grants']:
                if g['grant_id']==grant_id and g['state']=='active':
                    g['state']='revoked';self._write(d);return True
            return False
    def execute_read(self,r,grant_id=None):
        rid=getattr(r,'request_id','unknown');path=getattr(r,'path','')
        def fail(reason):return ActionReceipt(rid,grant_id,ACTION,'denied',reason,path)
        try:
            self._request(r)
            if not isinstance(grant_id,str):return fail('Explicit grant selection required')
            with _locked(self.path):
                d=self._read()
                if any(g['request_id']==rid and g['state']=='denied' for g in d['grants']):return fail('Request denied')
                g=next((g for g in d['grants'] if g['grant_id']==grant_id and self._matches(g,r)),None)
                if g is None:return fail('No valid matching grant')
                if g['scope']=='once':
                    g['state']='consumed';self._write(d)
                self.pending.pop(rid,None)
                canonical,identity=_checked_path(r.path)
                if canonical!=r.path or identity!=r.identity:return fail('File changed; select it again')
                flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
                fd=os.open(r.path,flags)
                try:
                    st=os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or _reparse(st) or _identity(st)!=r.identity:return fail('File identity mismatch')
                    raw=os.read(fd,MAX_BYTES+1)
                    if _identity(os.fstat(fd))!=r.identity or len(raw)!=r.size or len(raw)>MAX_BYTES:return fail('File changed during read')
                finally:os.close(fd)
                text=raw.decode('utf-8-sig')
                if not safe_text(text,lambda t:bool(SECRET.search(t)) or self.private(t)):return fail('Private or unsafe-looking text refused')
                return ActionReceipt(rid,grant_id,ACTION,'allowed','Read complete; separate inclusion approval required',path,len(raw),text)
        except Exception:return fail('Read refused; no attachment returned')


def build_approvals(parent,*,supervisor,on_status,is_busy):
    """Owner-only local metadata panel; never opens a granted file."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    from datetime import datetime
    import unicodedata

    panel=tk.Frame(parent,bg='#17191d')
    panel.grid_columnconfigure(0,weight=1)
    panel.grid_rowconfigure(2,weight=1)
    tk.Label(panel,text='Local approvals',font=('Segoe UI',20,'bold'),bg='#17191d',fg='#e7e9ec',anchor='w').grid(row=0,column=0,sticky='ew',pady=(8,4))
    tk.Label(panel,text='Read access only. Each grant is scoped to one file identity. Including its text in a message requires separate confirmation.',
             wraplength=640,justify='left',bg='#17191d',fg='#a3aab4',anchor='w').grid(row=1,column=0,sticky='ew',pady=(0,14))
    table=tk.Frame(panel,bg='#17191d')
    table.grid(row=2,column=0,sticky='nsew');table.grid_columnconfigure(0,weight=1);table.grid_rowconfigure(0,weight=1)
    columns=('action','file','scope','expiry','state')
    tree=ttk.Treeview(table,columns=columns,show='headings',selectmode='browse')
    for name,label,width in (('action','Action',140),('file','File',200),('scope','Scope',110),('expiry','Expires',150),('state','State',80)):
        tree.heading(name,text=label);tree.column(name,width=width,minwidth=65,stretch=True)
    tree.grid(row=0,column=0,sticky='nsew')
    scroll=ttk.Scrollbar(table,orient='vertical',command=tree.yview)
    scroll.grid(row=0,column=1,sticky='ns');tree.configure(yscrollcommand=scroll.set)
    rows={}
    status=tk.StringVar(value='')
    tk.Label(panel,textvariable=status,bg='#17191d',fg='#a3aab4',anchor='w').grid(row=3,column=0,sticky='ew',pady=(8,4))
    actions=tk.Frame(panel,bg='#17191d');actions.grid(row=4,column=0,sticky='ew')
    def safe_basename(path):
        name=str(path).replace('\\','/').rsplit('/',1)[-1]
        safe=''.join(c for c in name if not unicodedata.category(c).startswith('C'))
        return (safe[:45]+'…') if len(safe)>45 else safe or '(unnamed)'
    def refresh():
        rows.clear()
        for item in tree.get_children():tree.delete(item)
        try:
            for g in supervisor.list_grants():
                ident=g['grant_id'];rows[ident]=g
                basename=safe_basename(g['path'])+' · '+ident[:6]
                expiry=datetime.fromtimestamp(g['expires']).strftime('%Y-%m-%d %H:%M')
                scope={'once':'Once','conversation':'This chat','standing':'Exact file','deny':'Denied'}.get(g['scope'],'Unknown')
                tree.insert('','end',iid=ident,values=('Read text',basename,scope,expiry,g['state']))
            status.set(f'{len(rows)} approval records. Times shown in local time.' if rows else 'No approval records.')
        except Exception:
            rows.clear()
            for item in tree.get_children():tree.delete(item)
            status.set('Encrypted approval ledger unavailable. No access granted.')
    def revoke_selected():
        if is_busy():
            on_status('Finish or stop the current action before changing approvals.');return
        selection=tree.selection()
        if not selection:return on_status('Select an active approval to revoke.')
        g=rows.get(selection[0])
        if not g or g['state']!='active':
            on_status('Only active grants can be revoked.');return
        if not messagebox.askyesno('Revoke local approval',f"Revoke {g['scope']} read approval for {safe_basename(g['path'])}? This prevents future reads under this grant.",parent=panel):
            return
        try:
            changed=supervisor.revoke(g['grant_id'])
            refresh();on_status('Approval revoked.' if changed else 'Approval already inactive.')
        except Exception:
            on_status('Approval could not be revoked. No change confirmed.')
    ttk.Button(actions,text='Refresh',command=refresh).pack(side='left')
    ttk.Button(actions,text='Revoke selected approval',command=revoke_selected).pack(side='left',padx=8)
    refresh()
    return panel
