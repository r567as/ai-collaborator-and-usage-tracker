"""A lock on a file in local/, so two programs can't change the same data at once. The system releases it if a program dies."""
import os
import time

from . import config


class Busy(Exception):
    pass


class FileLock:
    def __init__(self, name, wait=0):
        self.name, self.wait, self.file = name, wait, None

    def __enter__(self):
        config.private_folder()
        self.file, end = open(config.LOCAL / self.name, "a+b"), time.monotonic() + self.wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= end:
                    self.file.close()
                    self.file = None
                    raise Busy(self.name) from None
                time.sleep(.05)

    def __exit__(self, *args):
        if self.file:
            self.file.close()  # Closing gives the lock back.
            self.file = None
