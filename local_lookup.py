"""Read-only, explicit public lookups; never receives chat history or memory."""
import html
import json
import local_browser
import re
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

USER_AGENT="NetNavi-Local-Prototyping/0.1 (local interactive desktop app; user-triggered lookups)"
SECRET=re.compile(r"\b(password|passcode|secret key|private key|api[_ ]?key|social security|SSN)\b|(?:sk-|ghp_)[A-Za-z0-9_-]{12,}",re.I)

def request(url,params,headers=None):
    req=Request(url+"?"+urlencode(params),headers={"User-Agent":USER_AGENT,"Accept":"application/json",**(headers or {})})
    with urlopen(req,timeout=7) as r:
        data=r.read(512*1024+1)
    if len(data)>512*1024:
        raise ValueError("Provider sent too much data.")
    return json.loads(data)

def clean(s):
    return " ".join(html.unescape(re.sub("<[^>]*>"," ",str(s))).split())

def outlook(code):
    if code in (0,): return "clear"
    if code in (1,2): return "partly cloudy"
    if code == 3: return "overcast"
    if code in (45,48): return "fog"
    if code in (51,53,55,56,57): return "drizzle"
    if code in (61,63,65,66,67,80,81,82): return "rain"
    if code in (71,73,75,77,85,86): return "snow"
    if code in (95,96,99): return "thunderstorms"
    return "conditions not classified"

def run(kind, query):
    query=query.strip()
    if not query or len(query)>240 or SECRET.search(query):
        return "Use a short public place name or search query, with no private credentials."
    if kind=="weather":
        city,_,region=query.partition(",")
        geocode="https://geocoding-api.open-meteo.com/v1/search"
        places=request(geocode,{"name":city.strip(),"count":10,"language":"en"}).get("results",[])
        tag=region.strip().casefold()
        ab={"nc":"north carolina","sc":"south carolina","va":"virginia","ny":"new york","ca":"california","fl":"florida","tx":"texas"}
        tag=ab.get(tag,tag)
        if tag:
            places=[g for g in places if tag in (" ".join(str(g.get(k,"")) for k in ("admin1","admin2","country","country_code"))).casefold()]
        if not places:
            return "I couldn't verify that location. Try a city and state or country."
        if len(places)>1 and not tag and ("admin1" in places[0] and places[0].get("admin1")!=places[1].get("admin1")):
            return "Which place? For example: "+", or ".join(" ".join(str(g.get(k,"")) for k in ("name","admin1")).strip() for g in places[:3])
        p=places[0]
        endpoint="https://api.open-meteo.com/v1/forecast"
        params={"latitude":round(p["latitude"],3),"longitude":round(p["longitude"],3),"current":"temperature_2m,weather_code","temperature_unit":"fahrenheit","timezone":"auto"}
        result=request(endpoint,params)
        c=result["current"]
        title=", ".join(p[k] for k in ("name","admin1") if p.get(k))
        return f"{title}: {c['temperature_2m']:g} F, {outlook(c['weather_code'])} as of {c['time'].replace('T',' ')} local time.\nSource: {endpoint}?{urlencode(params)}"
    if kind=="reference":
        endpoint="https://en.wikipedia.org/w/rest.php/v1/search/page"
        hits=request(endpoint,{"q":query,"limit":3}).get("pages",[])
        if not hits:
            return "No matching reference found."
        return "\n".join(f"{clean(x['title'])}: {clean(x.get('excerpt',''))[:230]}\nhttps://en.wikipedia.org/wiki/{quote(x['key'],safe='')}" for x in hits)
    if kind=='open_search':
        return local_browser.open_search(query)
    return local_browser.search(query,clean)
