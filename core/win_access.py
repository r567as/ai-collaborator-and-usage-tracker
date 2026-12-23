"""Read Windows directory permissions without creating a file, starting a client or changing an ACL."""
from contextlib import contextmanager, ExitStack
import ctypes as c
from ctypes import wintypes as w
import os

authz = c.WinDLL("authz", use_last_error=True)
security = c.WinDLL("advapi32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
P, D, S = c.c_void_p, w.DWORD, w.LPCWSTR
ptr, ref = c.POINTER, c.byref


def bind(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = types, result
    return fn


class Request(c.Structure):
    _fields_ = [("access", D), ("self_sid", P), ("objects", P), ("count", D), ("args", P)]


class Reply(c.Structure):
    _fields_ = [("count", D), ("granted", ptr(D)), ("audit", ptr(D)), ("error", ptr(D))]


lookup = bind(security, "LookupAccountNameW", w.BOOL, S, S, P, ptr(D), S, ptr(D), ptr(D))
manager = bind(authz, "AuthzInitializeResourceManager", w.BOOL, D, P, P, P, S, ptr(P))
release = bind(authz, "AuthzFreeResourceManager", w.BOOL, P)
context = bind(authz, "AuthzInitializeContextFromSid", w.BOOL, D, P, P, P, c.c_longlong, P, ptr(P))
close = bind(authz, "AuthzFreeContext", w.BOOL, P)
access = bind(authz, "AuthzAccessCheck", w.BOOL, D, P, ptr(Request), P, P, P, D, ptr(Reply), P)
descriptor = bind(security, "GetNamedSecurityInfoW", D, S, D, D, P, P, P, P, ptr(P))
length = bind(security, "GetSecurityDescriptorLength", D, P)
control = bind(security, "GetSecurityDescriptorControl", w.BOOL, P, ptr(w.WORD), ptr(D))
free = bind(kernel, "LocalFree", P, P)
open_dir = bind(kernel, "CreateFileW", P, S, D, D, P, D, D, P)
close_dir = bind(kernel, "CloseHandle", w.BOOL, P)


def account(name):
    """None means this Windows installation does not have that sandbox account."""
    sid, domain = c.create_string_buffer(68), c.create_unicode_buffer(256)
    computer = os.environ.get("COMPUTERNAME", ".")
    if lookup(None, computer + "\\" + name, sid, ref(D(len(sid))), domain, ref(D(len(domain))), ref(D())):
        return sid
    if c.get_last_error() == 1332:  # ERROR_NONE_MAPPED
        return None
    raise c.WinError(c.get_last_error())


def allowed(ctx, sd):
    granted, error = D(), D()
    request, reply = Request(0x02000000), Reply(1, c.pointer(granted), None, c.pointer(error))  # MAXIMUM_ALLOWED
    if not access(0, ctx, ref(request), None, sd, None, 0, ref(reply), None):
        raise c.WinError(c.get_last_error())
    if error.value not in (0, 5):
        raise c.WinError(error.value)
    return granted.value


@contextmanager
def sandbox(names):
    """Resolve local user and group rights once per dispatch. Reuse identical security descriptors."""
    with ExitStack() as cleanup:
        contexts, cache = {}, {}
        rm = P()
        for name in names:
            sid = account(name)
            if sid is None:
                continue
            if not rm:
                if not manager(1, None, None, None, "AI Hub", ref(rm)):  # no audit privileges needed
                    raise c.WinError(c.get_last_error())
                cleanup.callback(release, rm)
            ctx = P()
            if not context(0, sid, rm, None, 0, None, ref(ctx)):
                raise c.WinError(c.get_last_error())
            cleanup.callback(close, ctx)
            contexts[name] = ctx

        def inspect(path):
            if not contexts:
                return {}, ""
            sd = P()
            result = descriptor(str(path), 1, 7, None, None, None, None, ref(sd))  # owner, group and DACL
            if result:
                raise c.WinError(result)
            try:
                data = c.string_at(sd, length(sd))
                if data not in cache:
                    flags = w.WORD()
                    if not control(sd, ref(flags), ref(D())):
                        raise c.WinError(c.get_last_error())
                    inheritance = "protected" if flags.value & 0x1000 else "" if flags.value & 0x400 else "manual"
                    cache[data] = ({k:allowed(ctx, sd) for k,ctx in contexts.items()}, inheritance)
                return cache[data]
            finally:
                free(sd)
        yield inspect


def writable(path):
    # OPEN_EXISTING + BACKUP_SEMANTICS + OPEN_REPARSE_POINT. Request directory rights only.
    handle = open_dir(str(path), 6, 7, None, 3, 0x02200000, None)
    if handle == P(-1).value:
        if c.get_last_error() == 5:
            return False
        raise c.WinError(c.get_last_error())
    close_dir(handle)
    return True
