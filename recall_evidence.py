"""Bounded, in-memory reference selection for explicit conversational recall.

This is not a fact database or a model substitute. Return verbatim past
dialogue as untrusted evidence, never execute old utterances or persist an index.
"""
import re
import unicodedata

_STOP = set(("what was were did do does is are am i me my you your our us the a an "
             "of in on for to from about that this it and or please can could would "
             "should earlier previous previously past conversation conversations "
             "chat chats remember recall remind said told say tell ask asked "
             "specify specified give gave choose chose last time again answer "
             "reply only with if none provided otherwise unknown exact value "
             "before know saved mentioned information fact facts number numbers").split())
_PAST = re.compile(r"\b(?:remember|recall|earlier|previously|previous|last time|"
                   r"did i (?:say|specify|choose|tell)|did you (?:say|estimate|tell|give)|"
                   r"what (?:did) (?:i|you) (?:tell|mention|decide|choose))\b",re.I)
_ASSISTANT = re.compile(r"\b(?:did you (?:say|estimate|give|tell)|your (?:estimate|answer|reply))\b",re.I)
_SPECIAL = re.compile(r"<\|[^<>\r\n]{1,64}\|>")
_WORD = re.compile(r"[\w-]+",re.UNICODE)
_SENSITIVE = re.compile(r"\b(?:card number|credit card|debit card|security code|verification code|one.time code|"
                        r"cvv|cvc|pin code|otp|bank account|routing number|seed phrase)\b",re.I)
_PAYMENT_LIKE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

def private_like(text,is_private):
    return bool(is_private(text) or _SENSITIVE.search(text) or _PAYMENT_LIKE.search(text))

def safe_text(text, is_private):
    if not isinstance(text,str) or not text.strip() or text.lstrip().startswith("/") or private_like(text,is_private):
        return False
    if _SPECIAL.search(text):
        return False
    return not any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in text)

def safe_pairs(messages, is_private):
    """Keep entire recent user/assistant pairs; skip unsafe restored records."""
    selected=[]
    for i in range(len(messages)%2,len(messages)-1,2):
        pair=messages[i:i+2]
        if ([m.get("role") for m in pair]==["user","assistant"]
                and all(safe_text(m.get("content"),is_private) for m in pair)):
            selected.extend(pair)
    return selected

def _terms(text):
    return {w for w in _WORD.findall(text.casefold()) if len(w)>2 and w not in _STOP}

def select_evidence(question, messages, is_private):
    """Pick at most two complete verbatim relevant excerpts, oldest to newest.

    Selection isn't proof of truth. Keep conflicts visible, do not label a
    later ambiguous statement as authoritative. No special fixture patterns.
    """
    if not safe_text(question,is_private) or not _PAST.search(question):
        return []
    keys=_terms(question)
    if not keys:
        return []
    role="assistant" if _ASSISTANT.search(question) else "user"
    candidates=[]
    for i in range(len(messages)%2,len(messages)-1,2):
        pair=messages[i:i+2]
        if [m.get("role") for m in pair]!=["user","assistant"]:
            continue
        if not all(safe_text(m.get("content"),is_private) for m in pair):
            continue
        source=pair[1 if role=="assistant" else 0]["content"]
        # Extract complete source lines/sentences only; skip an oversized quote.
        for excerpt in re.split(r"(?<=[.!?])\s+|\n+",source):
            if not excerpt.strip() or len(excerpt.encode("utf-8"))>480:
                continue
            terms=_terms(excerpt)
            overlap=keys & terms
            if len(overlap)<2 and not any(len(w)>=5 for w in overlap):
                continue
            candidates.append((len(overlap),i//2,excerpt.strip()))
    if not candidates:
        return []
    # Top matches first, favour recency at tied relevance, then present
    # chronological order. This deliberately does not resolve conflicts.
    ordered=sorted(candidates,key=lambda c:(c[0],c[1]),reverse=True)
    chosen=[];seen=set()
    for _,turn,quote in ordered:
        if quote in seen:continue
        seen.add(quote)
        chosen.append({"source":role+"_history","turn":turn+1,"quote":quote})
        if len(chosen)==2:break
    return sorted(chosen,key=lambda item:item["turn"])
