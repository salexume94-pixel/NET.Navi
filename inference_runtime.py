"""Shared Windows inference server lifecycle."""
import msvcrt
import socket
import subprocess
import time
import urllib.request
import urllib.error
from pathlib import Path
from contextlib import contextmanager

BASE = Path(__file__).resolve().parent
ENGINE = BASE / "engine" / "llama-server.exe"
LOCK = BASE / ".inference.lock"


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(proc, base, cap=100):
    start = time.perf_counter()
    while time.perf_counter() - start < cap:
        if proc.poll() is not None:
            raise RuntimeError("Inference server exited during startup.")
        try:
            with urllib.request.urlopen(
                base + "/health", timeout=1
            ) as reply:
                if reply.status == 200:
                    return time.perf_counter() - start
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.2)
    raise TimeoutError("Inference server startup timed out.")


def stop_server(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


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

    if not model.is_file() or not ENGINE.is_file():
        raise FileNotFoundError("Model or inference engine missing.")

    with inference_lock():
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
            str(ENGINE),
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

        proc = subprocess.Popen(
            cmd,
            cwd=BASE,
            stdout=output,
            stderr=output,
            creationflags=getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        )

        try:
            ready = wait_ready(proc, url)
            yield proc, url, ready
        finally:
            stop_server(proc)
