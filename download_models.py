from concurrent.futures import ThreadPoolExecutor
import hashlib, pathlib, re, subprocess, sys
BASE=pathlib.Path(__file__).resolve().parent / "models"
quant="q4_k_m"
sources={
 "3b":[("7dabda4d13d513e3e842b20f0d435c732f172cbe","qwen2.5-3b-instruct-q4_k_m.gguf",2104932768,"626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d")],
 "7b":[("bb5d59e06d9551d752d08b292a50eb208b07ab1f","qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",3993201344,"dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db"),("bb5d59e06d9551d752d08b292a50eb208b07ab1f","qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",689872288,"539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a")]
}
model=sys.argv[1]
sources["4b"]=[("e87f176479d0855a907a41277aca2f8ee7a09523","Qwen3.5-4B-Q4_K_M.gguf",2740937888,"00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4")]
CHUNK=64*1024*1024
for rev,name,size,sha in sources[model]:
    target=BASE/name
    if target.exists():
        with target.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()==sha:
                print("Verified file already present:",target,flush=True); continue
        raise SystemExit("Existing output did not match expected digest; not overwriting it")
    url=f"https://huggingface.co/Qwen/Qwen2.5-{model.upper()}-Instruct-GGUF/resolve/{rev}/{name}"
    if model == "4b":
        url=f"https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/{rev}/{name}"
    directory=BASE/(name+".chunks")
    directory.mkdir(exist_ok=True)
    def fetch(pair):
        start,end=pair
        expected=end-start+1
        part=directory/f"{start:012d}.chunk"
        if part.exists() and part.stat().st_size==expected:
            return part
        tmp=part.with_suffix(".pending")
        hdr=part.with_suffix(".headers")
        subprocess.run(["curl.exe","-fsSL","--retry","3","--retry-max-time","75",
          "--connect-timeout","12","--max-time","140","--speed-time","25","--speed-limit","32768",
          "--max-filesize",str(expected),"--range",f"{start}-{end}","--dump-header",str(hdr),
          "--output",str(tmp),url], check=True)
        expected_header=f"content-range: bytes {start}-{end}/{size}"
        if expected_header not in hdr.read_text(errors="replace").lower() or tmp.stat().st_size!=expected:
            raise RuntimeError(f"incorrect range response {start}-{end}")
        tmp.replace(part)
        hdr.unlink()
        return part
    intervals=[(i,min(i+CHUNK,size)-1) for i in range(0,size,CHUNK)]
    print(f"Fetching {name}: {len(intervals)} verified byte ranges",flush=True)
    with ThreadPoolExecutor(max_workers=4) as ex:
        pieces=[]
        for i,p in enumerate(ex.map(fetch,intervals),1):
            pieces.append(p)
            if i==1 or i%4==0 or i==len(intervals):
                print(f"{name}: {i}/{len(intervals)} chunks complete",flush=True)
    tmp=BASE/(name+".assemble")
    digest=hashlib.sha256()
    with tmp.open("wb") as out:
        for p in pieces:
            with p.open("rb") as data:
                while b:=data.read(4*1024*1024):
                    digest.update(b)
                    out.write(b)
    if tmp.stat().st_size!=size or digest.hexdigest()!=sha:
        raise RuntimeError("assembled file digest mismatch; left chunks for diagnosis")
    tmp.replace(target)
    for p in pieces:
        p.unlink()
    directory.rmdir()
    print(f"SHA256 verified: {name} ({size} bytes)",flush=True)


