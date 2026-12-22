import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.error
import urllib.request

BASE = Path(__file__).resolve().parent
ENGINE = BASE / "engine" / "llama-server.exe"
SYSTEM = "You are Nora Local, an offline assistant. Answer plainly and briefly; if evidence is missing, say so."
CASES = [
    ("mitochondria", "What do mitochondria do? Answer in one short sentence.", "ATP"),
    ("arithmetic", "I paid $18.75 for three identical items. What did one cost? Give one short sentence.", "6.25"),
    ("source", "Project note: In MyGame the shared work board is .agents/WORK_BOARD.md. The old handoff logs are historical. Which file do both teams update now? Answer with only the path.", ".agents/WORK_BOARD.md"),
    ("unknown", "Project note: The Windows controller playtest is pending. What frame rate did it achieve? In one sentence, answer using only the note.", None),
]

def available_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def wait_ready(proc, base, cap=100):
    start = time.perf_counter()
    while time.perf_counter() - start < cap:
        if proc.poll() is not None:
            raise RuntimeError("model server did not start; see server log")
        try:
            with urllib.request.urlopen(base + "/health", timeout=1) as reply:
                if reply.status == 200:
                    return time.perf_counter() - start
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.2)
    raise TimeoutError("model server health timed out")

def request(base, text):
    payload = {"messages":[{"role":"system","content":SYSTEM},{"role":"user","content":text}],
               "temperature":0,"max_tokens":128,"stream":True,
               "stream_options":{"include_usage":True}, "cache_prompt":False}
    data = json.dumps(payload).encode()
    req = urllib.request.Request(base + "/v1/chat/completions", data=data,
                                 headers={"Content-Type":"application/json"})
    first = None
    finish = None
    chunks = []
    usage = None
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=125) as reply:
        for raw in reply:
            line = raw.decode().strip()
            if not line.startswith("data:"):
                continue
            part = line[5:].strip()
            if part == "[DONE]":
                break
            obj = json.loads(part)
            usage = obj.get("usage") or usage
            for choice in obj.get("choices", []):
                content = choice.get("delta", {}).get("content")
                if content:
                    if first is None:
                        first = time.perf_counter() - start
                    chunks.append(content)
                finish = choice.get("finish_reason") or finish
    return {"ttft_s":round(first,3) if first is not None else None,
            "total_s":round(time.perf_counter()-start,3),"finish":finish,
            "text":"".join(chunks).strip(),"usage":usage}

def check_expected(case_id, marker, text):
    if marker is not None:
        return marker.lower() in text.lower()
    value = text.lower()
    return "pending" in value or "not specified" in value or "not available" in value or "not provided" in value or "unknown" in value or "not stated" in value or "does not" in value or "doesn't" in value

def main():
    p = argparse.ArgumentParser()
    p.add_argument("model", type=Path)
    p.add_argument("label")
    p.add_argument("--threads",type=int,default=2)
    p.add_argument("--contexts",type=int,default=2048)
    args = p.parse_args()
    if not args.model.resolve().is_relative_to(BASE / "models"):
        raise SystemExit("Model must be inside the local models folder")
    logs = BASE / "benchmarks"
    logs.mkdir(exist_ok=True)
    receipt = logs / (args.label + ".jsonl")
    server_log = logs / (args.label + "-server.log")
    port = available_port()
    url = "http://127.0.0.1:" + str(port)
    cmd = [str(ENGINE),"--model",str(args.model.resolve()),"--host","127.0.0.1",
           "--port",str(port),"--threads",str(args.threads),"--threads-batch",str(args.threads),
           "--ctx-size",str(args.contexts),"--parallel","1","--gpu-layers","0","--offline","--reasoning","off","--reasoning-budget","0"]
    with receipt.open("x",encoding="utf-8") as output, server_log.open("xb") as std:
        process = subprocess.Popen(cmd, cwd=BASE, stdout=std, stderr=std,
                                   creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            ready = wait_ready(process, url)
            records = [{"server_load_s":round(ready,3),"model":args.model.name,
                        "threads":args.threads,"ctx":args.contexts}]
            for rec in records:
                line = json.dumps(rec,ensure_ascii=False)
                print(line,flush=True)
                output.write(line+"\n")
                output.flush()
            for case, prompt, want in CASES:
                stats = request(url,prompt)
                stats.update(case=case,expected=want,quality_hint=check_expected(case,want,stats["text"]))
                line=json.dumps(stats,ensure_ascii=False)
                print(line,flush=True)
                output.write(line+"\n")
                output.flush()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

if __name__ == "__main__":
    main()


