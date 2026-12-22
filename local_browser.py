
"""Read public search results from a separate Edge session. No API or login."""
import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlencode
import webbrowser

ROOT=Path(__file__).resolve().parent
HELPER=ROOT/"browser_search.cjs"

def page_url(query):
    return "https://duckduckgo.com/?"+urlencode({"q":query})

def open_search(query):
    if webbrowser.open_new_tab(page_url(query)):
        return "Opened the search in your regular browser. Nora doesn't read that browser session."
    return "Couldn't open a browser tab. Search here: "+page_url(query)

def search(query,clean):
    node=shutil.which("node.exe")
    try:
        if not node or not HELPER.is_file():
            raise OSError("Browser helper unavailable")
        proc=subprocess.run([node,str(HELPER)],input=query.encode("utf-8"),stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,cwd=ROOT,timeout=21,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        data=json.loads(proc.stdout)
        if not proc.returncode and data["status"]=="ok" and data["rows"]:
            return "Browser search results (DuckDuckGo, no key):\n"+"\n".join(
                f"{clean(r['title'])}: {clean(r['snippet'])}\n{r['url']}" for r in data["rows"])
        if data.get("status")=="blocked":
            return "The search site blocked automated access or asked for human verification. I won't bypass it. Type /open-search with your query to open it yourself."
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        pass
    return "The browser returned no usable results. I didn't switch to a search API. Type /open-search with your query to open it yourself."
