from __future__ import annotations
import json, re, uuid
from pathlib import Path
from local_memory import dpapi
from local_history import _locked, _atomic_write
from recall_evidence import safe_text
MAX_SPACES=64
MAX_TURNS=12
MAX_BLOB=16*1024*1024
ID_RE=re.compile(r'[0-9a-f]{32}\Z')
SECRET=re.compile(r'(?i)\b(?:password|passphrase|api[_ -]?key|access[_ -]?token|verification[_ -]?code|card[_ -]?number|cvv|cvc|otp|recovery phrase|private key|seed phrase|credentials?)\b|-----BEGIN [^-\r\n]*PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,})\b')
class ChatSpaceError(RuntimeError): pass
def _id(): return uuid.uuid4().hex
def _valid_id(v): return isinstance(v,str) and ID_RE.fullmatch(v) is not None
def _text(v,n):
    if not isinstance(v,str) or not 0<len(v)<=n or not v.strip() or '\x00' in v: return False
    try: v.encode('utf-8','strict'); return True
    except UnicodeError: return False
class ChatSpaces:
    def __init__(self,base_dir,protect=None,unprotect=None,private_turn=None):
        self.path=Path(base_dir)/'chat_spaces_v1.dpapi'
        if (protect is None)!=(unprotect is None): raise TypeError('Both cryptographic callbacks required')
        self.protect=protect or (lambda b:dpapi(b,True)); self.unprotect=unprotect or (lambda b:dpapi(b,False))
        self.private_turn=private_turn or (lambda t: t.lstrip().startswith('/') or bool(SECRET.search(t)))
    def _private(self,t): return not safe_text(t,self.private_turn)
    def _read(self):
        try:
            with self.path.open('rb') as f: blob=f.read(MAX_BLOB+1)
        except FileNotFoundError: return {'version':1,'spaces':{}}
        try:
            if not blob or len(blob)>MAX_BLOB: raise ValueError()
            plain=self.unprotect(blob)
            if not isinstance(plain,bytes) or len(plain)>MAX_BLOB: raise ValueError()
            data=json.loads(plain)
            if not isinstance(data,dict) or set(data)!={'version','spaces'} or type(data['version']) is not int or data['version']!=1: raise ValueError()
            spaces=data['spaces']
            if not isinstance(spaces,dict) or len(spaces)>MAX_SPACES: raise ValueError()
            for k,s in spaces.items():
                if not _valid_id(k) or not isinstance(s,dict): raise ValueError()
                old={'title','enabled','revision','turns'}
                if set(s) not in (old,old|{'pinned','title_origin'}): raise ValueError()
                if 'pinned' not in s:
                    s['pinned']=False
                    s['title_origin']='generic' if s['title']=='New Chat' else 'manual'
                if type(s['pinned']) is not bool or s['title_origin'] not in ('generic','manual','auto'): raise ValueError()
                if not _text(s['title'],80) or type(s['enabled']) is not bool or not _valid_id(s['revision']): raise ValueError()
                if not isinstance(s['turns'],list) or len(s['turns'])>MAX_TURNS: raise ValueError()
                for t in s['turns']:
                    if not isinstance(t,dict) or set(t)!={'user','assistant'} or not _text(t['user'],1600) or not _text(t['assistant'],2400): raise ValueError()
            return data
        except Exception: raise ChatSpaceError('Encrypted chat spaces could not be opened; nothing was changed.') from None
    def _write(self,data):
        blob=self.protect(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
        if not isinstance(blob,bytes) or not blob or len(blob)>MAX_BLOB: raise ChatSpaceError('Encrypted chat space write refused')
        _atomic_write(self.path,blob)
    def _space(self,data,ident):
        if not _valid_id(ident) or ident not in data['spaces']: raise ChatSpaceError('Unknown chat space')
        return data['spaces'][ident]
    def list_spaces(self):
        with _locked(self.path):
            return [dict(id=k,title=s['title'] if s['enabled'] or s['title_origin']!='auto' else 'New Chat',enabled=s['enabled'],pinned=s['pinned']) for k,s in self._read()['spaces'].items()]
    def create(self,title='New Chat'):
        if not _text(title,80) or self._private(title): raise ValueError('Invalid chat title')
        with _locked(self.path):
            data=self._read()
            if len(data['spaces'])>=MAX_SPACES: raise ChatSpaceError('Chat space limit reached; no chat was removed')
            i=_id(); data['spaces'][i]=dict(title=title,enabled=False,revision=_id(),turns=[],pinned=False,title_origin='generic' if title=='New Chat' else 'manual'); self._write(data); return i
    def snapshot(self,i):
        with _locked(self.path):
            s=self._space(self._read(),i)
            turns=[dict(t) for t in s['turns'] if not self._private(t['user']) and not self._private(t['assistant'])] if s['enabled'] else []
            return s['enabled'],s['revision'],turns
    select=snapshot
    def is_current(self,i,r):
        with _locked(self.path): return self._space(self._read(),i)['revision']==r
    def display_if_current(self,i,r,callback,*,require_enabled=False):
        with _locked(self.path):
            s=self._space(self._read(),i)
            if s['revision']!=r or require_enabled and not s['enabled']: return False
            callback(); return True
    def set_enabled(self,i,enabled):
        if type(enabled) is not bool: raise TypeError('Consent must be explicit boolean')
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if s['enabled']!=enabled:
                s['enabled']=enabled
                if not enabled: self._reset_auto_title(s)
                s['revision']=_id(); self._write(d)
            return s['revision']
    def append_if_current(self,i,r,user,assistant):
        if not _text(user,1600) or not _text(assistant,2400) or self._private(user) or self._private(assistant): return None
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if not s['enabled'] or s['revision']!=r: return None
            if len(s['turns'])>=MAX_TURNS: raise ChatSpaceError('Chat storage full; no saved turns removed. Start a new chat or explicitly clear this one.')
            s['turns'].append(dict(user=user,assistant=assistant)); s['revision']=_id(); self._write(d); return s['revision']
    def rename(self,i,title):
        if not _text(title,80) or self._private(title): raise ValueError('Invalid chat title')
        with _locked(self.path):
            d=self._read(); s=self._space(d,i); s['title']=title; s['title_origin']='manual'; self._write(d)
    def clear(self,i):
        with _locked(self.path):
            d=self._read(); s=self._space(d,i); s['turns']=[]; self._reset_auto_title(s); s['revision']=_id(); self._write(d); return s['revision']

    def _visible_offset(self,s,index):
        """Map the displayed pair index to its stored pair without exposing hidden pairs."""
        if type(index) is not int or index<0: return None
        for offset,t in enumerate(s['turns']):
            if self._private(t['user']) or self._private(t['assistant']): continue
            if index==0: return offset
            index-=1
        return None

    def edit_turn(self,i,r,index,user,assistant):
        """Edit one visible completed pair only with current consent and revision."""
        if not _text(user,1600) or not _text(assistant,2400) or self._private(user) or self._private(assistant): return None
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if not s['enabled'] or s['revision']!=r: return None
            offset=self._visible_offset(s,index)
            if offset is None: return None
            s['turns'][offset]=dict(user=user,assistant=assistant); self._reset_auto_title(s)
            s['revision']=_id(); self._write(d); return s['revision']

    def delete_turn(self,i,r,index):
        """Delete one visible completed pair; invalidate all prior request tokens."""
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if not s['enabled'] or s['revision']!=r: return None
            offset=self._visible_offset(s,index)
            if offset is None: return None
            del s['turns'][offset]; self._reset_auto_title(s)
            s['revision']=_id(); self._write(d); return s['revision']

    @staticmethod
    def _reset_auto_title(s):
        if s['title_origin']=='auto':
            s['title']='New Chat'; s['title_origin']='generic'

    def set_pinned(self,i,pinned):
        if type(pinned) is not bool: raise TypeError('Pinned state must be a boolean')
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if s['pinned']!=pinned:
                s['pinned']=pinned; self._write(d)

    @staticmethod
    def _topic_title(text):
        """Conservative local topic classification, never copy arbitrary user tokens."""
        topics=(
            (r'\b(?:blender|bpy|mesh|glb|uv|rigging|hair physics)\b','Blender and 3D modeling'),
            (r'\b(?:godot|gdscript|mygame|game design|level design|character creator)\b','Game development'),
            (r'\b(?:python|javascript|typescript|code|coding|debug|programming)\b','Programming and debugging'),
            (r'\b(?:github|git|pull request|branch|commit)\b','Repository work'),
            (r'\b(?:ella|model|inference|ai|memory recall|benchmark)\b','AI and model work'),
            (r'\b(?:research|investigate|evidence|sources|study)\b','Research and study'),
            (r'\b(?:plan|schedule|meeting|roadmap|task)\b','Planning and tasks'),
            (r'\b(?:math|calculate|equation|multiply|arithmetic)\b','Math and calculations'),
            (r'\b(?:write|draft|story|essay|novel|poem)\b','Writing and ideas'),
            (r'\b(?:hello|hey|good morning|how are you)\b','General conversation'),
        )
        for pattern,label in topics:
            if re.search(pattern,text,re.I): return label
        return 'General conversation'

    def auto_title_if_current(self,i,r,title=None):
        """Classify first retained safe pair, not transient input or model output."""
        with _locked(self.path):
            d=self._read(); s=self._space(d,i)
            if not s['enabled'] or s['revision']!=r or s['title_origin']!='generic': return False
            first=next((t for t in s['turns'] if not self._private(t['user']) and not self._private(t['assistant'])),None)
            if first is None: return False
            derived=self._topic_title(first['user'])
            # Caller-supplied text cannot introduce arbitrary conversation data into metadata.
            if title is not None and title!=derived: return False
            if not _text(derived,60) or self._private(derived): return False
            s['title']=derived; s['title_origin']='auto'; self._write(d); return True
