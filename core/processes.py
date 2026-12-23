"""Keeps a program and everything it starts together, so nothing goes on changing files after a task has ended."""
import os
import signal
import subprocess
import threading

PIPE, DEVNULL = subprocess.PIPE, subprocess.DEVNULL
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCK, ACTIVE = threading.Lock(), set()

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("min_set", ctypes.c_size_t), ("max_set", ctypes.c_size_t),
                    ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class _Limits(ctypes.Structure):
        _fields_ = [("basic", _Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _k.CreateJobObjectW.restype, _k.CreateJobObjectW.argtypes = wintypes.HANDLE, [ctypes.c_void_p, wintypes.LPCWSTR]
    _k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k.CloseHandle.argtypes = [wintypes.HANDLE]
    _n = ctypes.WinDLL("ntdll")
    _n.NtResumeProcess.argtypes, _n.NtResumeProcess.restype = [wintypes.HANDLE], ctypes.c_long


def _job(proc):
    """A Windows job that ends with the hub. A program may still leave it on purpose (breakaway)."""
    job = _k.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = _Limits()
    limits.basic.flags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    if _k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) and _k.AssignProcessToJobObject(job, int(proc._handle)):
        return job
    _k.CloseHandle(job)
    return None


class Group:
    def __init__(self, args, **options):
        # On Windows it starts asleep, so it can't start anything before it belongs to the job.
        self.proc = subprocess.Popen(args, creationflags=HIDDEN | (0x4 if os.name == "nt" else 0), start_new_session=os.name != "nt", **options)
        self.job, self.lock, self.ended = None, threading.Lock(), False
        if os.name == "nt":
            self.job = _job(self.proc)
            if _n.NtResumeProcess(int(self.proc._handle)) < 0:
                self.end()
                raise OSError("The program could not be started")
        with LOCK:
            ACTIVE.add(self)

    def end(self):
        """End the program and whatever it left running."""
        with self.lock:
            if self.ended:
                return
            self.ended = True
            if os.name != "nt":
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
            elif self.job:
                _k.TerminateJobObject(self.job, 1)
                _k.CloseHandle(self.job)
                self.job = None
            elif self.proc.poll() is None:
                subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=HIDDEN)
            if self.proc.poll() is None:
                self.proc.kill()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                pass
        with LOCK:
            ACTIVE.discard(self)


def end_all():
    with LOCK:
        groups = list(ACTIVE)
    for group in groups:
        group.end()
