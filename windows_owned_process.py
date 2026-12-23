"""Windows-only atomic job-owned subprocess creation.

The unnamed job is never inherited. Its last handle closes on parent death,
including forced termination. Every server starts in the job atomically via
PROC_THREAD_ATTRIBUTE_JOB_LIST; unsupported or denied creation fails closed.
"""
import ctypes as C
from ctypes import wintypes as W
import msvcrt
import os
import subprocess
import socket
import struct

K = C.WinDLL("kernel32", use_last_error=True)
SIZE = C.c_size_t


class BasicLimits(C.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", C.c_int64),
        ("PerJobUserTimeLimit", C.c_int64),
        ("LimitFlags", W.DWORD),
        ("MinimumWorkingSetSize", SIZE),
        ("MaximumWorkingSetSize", SIZE),
        ("ActiveProcessLimit", W.DWORD),
        ("Affinity", SIZE),
        ("PriorityClass", W.DWORD),
        ("SchedulingClass", W.DWORD),
    ]


class IoCounters(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount"
    )]


class ExtendedLimits(C.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
        ("ProcessMemoryLimit", SIZE), ("JobMemoryLimit", SIZE),
        ("PeakProcessMemoryUsed", SIZE), ("PeakJobMemoryUsed", SIZE),
    ]


class StartupInfo(C.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("lpReserved", W.LPWSTR),
        ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
        ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD),
        ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
        ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
        ("dwFlags", W.DWORD), ("wShowWindow", W.WORD),
        ("cbReserved2", W.WORD), ("lpReserved2", C.c_void_p),
        ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
        ("hStdError", W.HANDLE),
    ]


class StartupInfoEx(C.Structure):
    _fields_ = [("StartupInfo", StartupInfo), ("attributes", C.c_void_p)]


class ProcessInfo(C.Structure):
    _fields_ = [
        ("hProcess", W.HANDLE), ("hThread", W.HANDLE),
        ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD),
    ]


def bind(name, result, *args):
    fn = getattr(K, name)
    fn.restype = result
    fn.argtypes = args
    return fn


ptr = C.c_void_p
close_handle = bind("CloseHandle", W.BOOL, W.HANDLE)
create_job = bind("CreateJobObjectW", W.HANDLE, ptr, W.LPCWSTR)
set_job = bind("SetInformationJobObject", W.BOOL, W.HANDLE, C.c_int, ptr, W.DWORD)
init_attrs = bind("InitializeProcThreadAttributeList", W.BOOL, ptr, W.DWORD,
                  W.DWORD, C.POINTER(SIZE))
update_attrs = bind("UpdateProcThreadAttribute", W.BOOL, ptr, W.DWORD,
                    SIZE, ptr, SIZE, ptr, ptr)
delete_attrs = bind("DeleteProcThreadAttributeList", None, ptr)
create_process = bind("CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, ptr,
                      ptr, W.BOOL, W.DWORD, ptr, W.LPCWSTR, ptr,
                      C.POINTER(ProcessInfo))
wait_process = bind("WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
exit_code = bind("GetExitCodeProcess", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
terminate_process = bind("TerminateProcess", W.BOOL, W.HANDLE, W.UINT)
current_process = bind("GetCurrentProcess", W.HANDLE)
duplicate_handle = bind("DuplicateHandle", W.BOOL, W.HANDLE, W.HANDLE,
                        W.HANDLE, C.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD)


def checked(result):
    if not result:
        raise C.WinError(C.get_last_error())
    return result


def duplicate_for_child(file):
    handle = W.HANDLE()
    parent = current_process()
    checked(duplicate_handle(parent, msvcrt.get_osfhandle(file.fileno()),
                             parent, C.byref(handle), 0, True, 2))
    return handle.value


class OwnedProcess:
    """Minimal Popen-compatible handle for the exact spawned child."""
    def __init__(self, info, job, cmd):
        self._info = info
        self._job = job
        self.pid = 0
        self.args = cmd
        self.returncode = None

    @property
    def _process(self):
        return self._info.hProcess

    @_process.setter
    def _process(self, handle):
        self._info.hProcess = handle

    def __del__(self):
        # If Python cancellation lands between allocation and caller assignment,
        # dropping this object must still close both native handles. No fallback
        # kill by name, no wait inside garbage collection.
        for attr in ("_job", "_process"):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    close_handle(handle)
                except Exception:
                    pass
                setattr(self, attr, None)

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        result = wait_process(self._process, 0)
        if result == 258:
            return None
        if result != 0:
            raise C.WinError(C.get_last_error())
        code = W.DWORD()
        checked(exit_code(self._process, C.byref(code)))
        self.returncode = code.value
        return self.returncode

    def wait(self, timeout=None):
        timeout_ms = 0xffffffff if timeout is None else min(
            0xfffffffe, max(0, int(timeout * 1000)))
        result = wait_process(self._process, timeout_ms)
        if result == 258:
            raise subprocess.TimeoutExpired(self.args, timeout)
        if result != 0:
            raise C.WinError(C.get_last_error())
        return self.poll()

    def terminate(self):
        if self.poll() is None:
            if not terminate_process(self._process, 1) and self.poll() is None:
                raise C.WinError(C.get_last_error())

    kill = terminate

    def close(self):
        # Closing the non-inheritable job kills every member, not a name/PID.
        # Wait for the actual root before permitting another inference request.
        if self._job:
            checked(close_handle(self._job))
            self._job = None
        if self._process:
            try:
                self.wait(timeout=10)
            finally:
                checked(close_handle(self._process))
                self._process = None


def spawn_owned(cmd, cwd, output=subprocess.DEVNULL, *, input_stream=None):
    """Create a process already assigned to its kill-on-close job.

    Raises on unsupported Windows or incompatible nested-job restrictions;
    never launches through an unowned fallback. Supports DEVNULL or an open
    output file object. An optional caller-owned binary input stream is
    duplicated for the same exact child; existing callers retain DEVNULL.
    """
    attrs = None
    handles = []
    proc = ProcessInfo()
    owned = OwnedProcess(proc, None, cmd)
    initialized = False
    success = False
    try:
        owned._job = checked(create_job(None, None))
        job = owned._job
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000
        checked(set_job(job, 9, C.byref(limits), C.sizeof(limits)))
        size = SIZE()
        # Expected probe failure ERROR_INSUFFICIENT_BUFFER (122).
        if init_attrs(None, 2, 0, C.byref(size)) or C.get_last_error() != 122:
            raise RuntimeError("Could not size Windows process attributes.")
        attrs = C.create_string_buffer(size.value)
        checked(init_attrs(attrs, 2, 0, C.byref(size)))
        initialized = True
        jobs = (W.HANDLE * 1)(job)
        checked(update_attrs(attrs, 0, 0x0002000D, jobs,
                             C.sizeof(jobs), None, None))
        with open(os.devnull, "rb") as stdin, open(os.devnull, "wb") as nullout:
            handles.append(duplicate_for_child(stdin if input_stream is None else input_stream))
            handles.append(duplicate_for_child(
                nullout if output == subprocess.DEVNULL else output))
            inherit = (W.HANDLE * 2)(*handles)
            checked(update_attrs(attrs, 0, 0x00020002, inherit,
                                 C.sizeof(inherit), None, None))
            si = StartupInfoEx()
            si.StartupInfo.cb = C.sizeof(si)
            si.StartupInfo.dwFlags = 0x100
            si.StartupInfo.hStdInput = handles[0]
            si.StartupInfo.hStdOutput = handles[1]
            si.StartupInfo.hStdError = handles[1]
            si.attributes = C.cast(attrs, ptr)
            command = C.create_unicode_buffer(subprocess.list2cmdline(cmd))
            checked(create_process(str(cmd[0]), command, None, None, True,
                                   0x00080000 | 0x08000000, None,
                                   str(cwd), C.byref(si), C.byref(proc)))
        owned.pid = proc.dwProcessId
        success = True
        return owned
    finally:
        if initialized:
            delete_attrs(attrs)
        for handle in handles:
            close_handle(handle)
        if proc.hThread:
            close_handle(proc.hThread)
        if not success:
            owned.__del__()

def owns_listener(pid, port):
    """Require an IPv4 TCP listener belonging to precisely our server PID."""
    api = C.WinDLL("iphlpapi", use_last_error=True)
    table = api.GetExtendedTcpTable
    table.restype = W.DWORD
    table.argtypes = [ptr, C.POINTER(W.DWORD), W.BOOL, W.ULONG,
                      C.c_int, W.ULONG]
    size = W.DWORD()
    # AF_INET and TCP_TABLE_OWNER_PID_LISTENER. Retry if table grows.
    for _ in range(4):
        buffer = C.create_string_buffer(size.value) if size.value else None
        err = table(buffer, C.byref(size), False, socket.AF_INET, 3, 0)
        if err == 122:
            continue
        if err != 0:
            raise C.WinError(err)
        raw = buffer.raw
        count, = struct.unpack_from("<I", raw)
        if len(raw) < 4 + count * 24:
            raise RuntimeError("Invalid Windows TCP listener table.")
        for i in range(count):
            state, address, local_port, _, _, owner = struct.unpack_from(
                "<6I", raw, 4 + i * 24)
            if (state == 2 and owner == pid
                    and struct.pack("<I", address) == socket.inet_aton("127.0.0.1")
                    and socket.ntohs(local_port & 0xffff) == port):
                return True
        return False
    raise RuntimeError("Windows TCP listener table changed repeatedly.")
