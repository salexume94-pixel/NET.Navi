
"""General search with independent providers and no automatic browsing of results."""
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from local_memory import Notes

ROOT=Path(__file__).resolve().parent
KEYS=ROOT/"private"/"search-keys.dat"
CLI=ROOT/"search-tools"/"node_modules"/"@tavily"/"cli"/"dist"/"cli.js"
ENV={"tavily":"TAVILY_API_KEY","serpapi":"SERPAPI_API_KEY","brave":"BRAVE_SEARCH_API_KEY"}
LABEL={"tavily":"Tavily","serpapi":"SerpApi","brave":"Brave","keyless":"Tavily (no key)"}
MAX=512*1024

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def settings():
    local=Notes(KEYS).items
    return {p:(local.get(p) or os.environ.get(v)) for p,v in ENV.items()}

def configure(provider):
    if provider not in ENV:
        raise ValueError("Choose tavily, serpapi, or brave.")
    key=getpass.getpass(f"Paste your {LABEL[provider]} key (hidden; Enter to cancel): ").strip()
    if not key:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_.-]{12,256}",key):
        raise ValueError("That does not look like an API key.")
    Notes(KEYS).change(provider,key)
    return True

def fetch(url,timeout,params=None,body=None,headers=None):
    if params:
        url+="?"+urlencode(params)
    data=json.dumps(body).encode() if body is not None else None
    req=Request(url,data=data,headers={"User-Agent":"NetNavi-Local/0.2","Accept":"application/json",
                                      **({"Content-Type":"application/json"} if data else {}),**(headers or {})})
    with build_opener(NoRedirect()).open(req,timeout=timeout) as response:
        raw=response.read(MAX+1)
    if len(raw)>MAX:
        raise ValueError("Oversized response")
    return json.loads(raw)

def keyless(query,timeout):
    node=shutil.which("node.exe")
    if not node or not CLI.is_file():
        return []
    # Do not forward application secrets or any existing Tavily account config.
    env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","PATH","TEMP","TMP"}}
    config=ROOT/"search-tools"/"anonymous-home"
    config.mkdir(exist_ok=True)
    env.update({"USERPROFILE":str(config),"HOME":str(config),"XDG_CONFIG_HOME":str(config),
                "APPDATA":str(config),"LOCALAPPDATA":str(config)})
    proc=subprocess.run([node,str(CLI),"search","--max-results","4","--json","--",query],
                        env=env,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                        timeout=timeout,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode or len(proc.stdout)>MAX:
        return []
    return json.loads(proc.stdout).get("results",[])

def provider(name,query,key,timeout):
    if name=="tavily":
        return fetch("https://api.tavily.com/search",timeout,body={"query":query,"max_results":4,
                "search_depth":"basic","auto_parameters":False},
                headers={"Authorization":"Bearer "+key}).get("results",[])
    if name=="serpapi":
        return fetch("https://serpapi.com/search.json",timeout,
                params={"engine":"google","q":query,"api_key":key}).get("organic_results",[])
    if name=="brave":
        return fetch("https://api.search.brave.com/res/v1/web/search",timeout,
                params={"q":query,"count":4},headers={"X-Subscription-Token":key}).get("web",{}).get("results",[])
    return keyless(query,timeout)

def search(query,clean,runner=provider,tokens=None,clock=time.monotonic):
    keys=settings() if tokens is None else tokens
    deadline=clock()+10
    # Regular no-card allowance first, then anonymous fair-use, then separate backups.
    for name in ("tavily","keyless","serpapi","brave"):
        if name!="keyless" and not keys.get(name):
            continue
        remaining=deadline-clock()
        if remaining<0.5:
            break
        try:
            hits=runner(name,query,keys.get(name),min(3.8,remaining))
            lines=[]
            for row in (hits or [])[:8]:
                url=row.get("url") or row.get("link") or ""
                parts=urlsplit(url)
                if parts.scheme!="https" or not parts.hostname or parts.username or any(c.isspace() for c in url):
                    continue
                snippet=row.get("content") or row.get("snippet") or row.get("description") or ""
                lines.append(f"{clean(row.get('title',''))[:130]}: {clean(snippet)[:240]}\n{url}")
                if len(lines)==4:
                    break
            if lines:
                return f"Search results via {LABEL[name]}:\n"+"\n".join(lines)
        except (OSError,ValueError,TypeError,AttributeError,subprocess.SubprocessError):
            # Provider URLs/errors can contain secrets; never output the exception.
            continue
    return "I couldn't get web results from the available providers. No verified answer. You can search in your browser or try again later."
