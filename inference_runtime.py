"""Shared Windows inference server lifecycle."""
import msvcrt
import socket
import subprocess
import time
import urllib.request
import urllib.error
from windows_owned_process import spawn_owned, owns_listener
from engine_selection import resolve_engine
from pathlib import Path
from contextlib import contextmanager

BASE = Path(__file__).resolve().parent
ENGINE = BASE / "engine" / "llama-server.exe"
LOCK = BASE / ".inference.lock"


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _NoReadinessRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def wait_ready(proc, base, cap=100):
    start = time.perf_counter()
    port = int(base.rsplit(":", 1)[1])
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoReadinessRedirect())
    while time.perf_counter() - start < cap:
        if proc.poll() is not None:
            raise RuntimeError("Inference server exited during startup.")
        if not owns_listener(proc.pid, port):
            time.sleep(0.2)
            continue
        try:
            with opener.open(
                base + "/health", timeout=1
            ) as reply:
                if (reply.status == 200 and proc.poll() is None
                        and owns_listener(proc.pid, port)):
                    return time.perf_counter() - start
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.2)
    raise TimeoutError("Inference server startup timed out.")


@contextmanager
def inference_lock():
    with LOCK.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(
                handle.fileno(), msvcrt.LK_NBLCK, 1
            )
        except OSError as exc:
            raise RuntimeError(
                "Another Nora inference session is active. "
                "Close it before starting another."
            ) from exc

        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(
                handle.fileno(), msvcrt.LK_UNLCK, 1
            )


@contextmanager
def launch_server(model, threads=4, context=4096,
                  output=subprocess.DEVNULL):
    model = Path(model).resolve()

    if not model.is_file():
        raise FileNotFoundError("Model missing.")

    with inference_lock():
        engine = resolve_engine(BASE, ENGINE)
        if not engine.is_file():
            raise FileNotFoundError("Inference engine missing.")
        existing = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq llama-server.exe",
             "/FO", "CSV", "/NH"],
            text=True, errors="replace"
        )

        if '"llama-server.exe"' in existing.lower():
            raise RuntimeError(
                "An existing llama-server process was detected. "
                "Inspect it before starting another server."
            )

        port = available_port()
        url = f"http://127.0.0.1:{port}"

        cmd = [
            str(engine),
            "-m", str(model),
            "--host", "127.0.0.1",
            "--port", str(port),
            "-t", str(threads),
            "-tb", str(threads),
            "-c", str(context),
            "-np", "1",
            "-ngl", "0",
            "--offline",
            "--reasoning", "off",
            "--reasoning-budget", "0"
        ]

        proc = None
        try:
            proc = spawn_owned(cmd, cwd=engine.parent if engine != ENGINE else BASE, output=output)
            ready = wait_ready(proc, url)
            yield proc, url, ready
        finally:
            if proc is not None:
                proc.close()
