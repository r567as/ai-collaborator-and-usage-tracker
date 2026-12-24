"""Shows Windows notifications and says which one was clicked. core/popup.py starts it as a program of its own.

It reads one JSON object per line: {"id", "title", "text", "image", "profile"}. It writes {"id", "shown"}, {"id", "error"} or
{"id", "clicked", "raised"}. After a click it brings the hub's window to the front, if there is one. It ends when its input ends. Notifications stay in the notification centre after that.

Python has no built-in way to call this part of Windows, so the few functions are called by their position in each
interface. The numbers come from windows.ui.notifications.idl and windows.data.xml.dom.idl in the Windows SDK."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import uuid
from xml.sax.saxutils import escape, quoteattr

APP, NAME = "AICollaborator.Hub", "AI Collaborator"  # What Windows calls the program, without spaces, and the name it shows above the pop-up
PLACE = "Software\\Classes\\AppUserModelId\\" + APP
ENTRY = """$ErrorActionPreference = 'Stop'
function Entry($do, $more) {
    $all = @{hDefKey = [uint32]2147483649; sSubKeyName = $env:HUB_KEY} + $more
    $done = Invoke-CimMethod -Namespace root/default -ClassName StdRegProv -MethodName $do -Arguments $all
    if ($done.ReturnValue -ne 0) { exit 1 }
}
Entry CreateKey @{}
Entry SetStringValue @{sValueName = 'DisplayName'; sValue = $env:HUB_NAME}
Entry SetStringValue @{sValueName = 'IconUri'; sValue = $env:HUB_ICON}
"""
XML = "Windows.Data.Xml.Dom.XmlDocument"
TOAST = "Windows.UI.Notifications.ToastNotification"
MANAGER = "Windows.UI.Notifications.ToastNotificationManager"
IDS = dict(xml="f7f3a506-1e87-42d6-bcfb-b8c809fa5494", xml_io="6cd0e74e-ee65-4489-9ebf-ca43e87ba637",
           toast_factory="04124b20-82c6-4229-b109-fd9ed4662b53", manager="50ac103f-d235-4598-bbef-98fe4d1a3ad4",
           clicked="ab54de2d-97d9-5528-b6ad-105afe156530", unknown="00000000-0000-0000-c000-000000000046",
           agile="94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")
OFF = {1: "Windows has notifications from the hub turned off", 2: "Windows has notifications turned off",
       3: "Notifications are turned off by your organization", 4: "Windows doesn't allow notifications from the hub"}
P = ctypes.c_void_p
KEEP = 50  # Older notifications stay visible, but can no longer be clicked.
SHOWN, LISTENERS = [], []
speaking = threading.Lock()


def guid(name):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(IDS[name]).bytes_le)


def ok(code):
    if code < 0:
        raise OSError(f"Windows error {code & 0xffffffff:#010x}")


def call(thing, place, *args):
    """Call the function at this place in the interface's table."""
    table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(P))[0], ctypes.POINTER(P))
    kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else P for a in args]
    ok(ctypes.WINFUNCTYPE(ctypes.c_long, P, *kinds)(table[place])(thing, *args))


class Used(list):
    """Gives back every object that was added to it at the end of a with block."""
    def __enter__(self):
        return self

    def new(self):
        self.append(P())
        return self[-1]

    def __exit__(self, *_):
        for thing in reversed(self):
            release(thing)


def release(thing):
    if thing:
        table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(P))[0], ctypes.POINTER(P))
        ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(table[2])(thing)


def ask(thing, name):
    found = P()
    call(thing, 0, ctypes.byref(guid(name)), ctypes.byref(found))
    return found


class Text:
    """A Windows string for the length of a with block."""
    def __init__(self, value):
        self.value, self.handle = value, P()

    def __enter__(self):
        size = len(self.value.encode("utf-16-le")) // 2
        ok(combase.WindowsCreateString(ctypes.c_wchar_p(self.value), ctypes.c_uint32(size), ctypes.byref(self.handle)))
        return self.handle

    def __exit__(self, *_):
        combase.WindowsDeleteString(self.handle)


def factory(name, interface):
    found = P()
    with Text(name) as handle:
        ok(combase.RoGetActivationFactory(handle, ctypes.byref(guid(interface)), ctypes.byref(found)))
    return found


class Listener:
    """An object with the four functions Windows needs to report a click. It counts who still holds it, as Windows expects."""
    def __init__(self, action):
        self.action, self.count, self.lock = action, 0, threading.Lock()
        wanted = {bytes(guid(n)) for n in ("clicked", "unknown", "agile")}

        def query(this, name, out):
            good = ctypes.string_at(name, 16) in wanted
            ctypes.cast(out, ctypes.POINTER(P))[0] = this if good else None
            if good:
                self.change(1)
            return 0 if good else -2147467262  # E_NOINTERFACE

        def invoke(*_):
            self.action()
            return 0
        kinds = [ctypes.WINFUNCTYPE(ctypes.c_long, P, P, P), ctypes.WINFUNCTYPE(ctypes.c_ulong, P),
                 ctypes.WINFUNCTYPE(ctypes.c_ulong, P), ctypes.WINFUNCTYPE(ctypes.c_long, P, P, P)]
        self.functions = [kind(f) for kind, f in zip(kinds, (query, lambda _: self.change(1), lambda _: self.change(-1), invoke))]
        self.table = (P * 4)(*[ctypes.cast(f, P) for f in self.functions])
        self.this = (P * 1)(ctypes.addressof(self.table))
        self.pointer = ctypes.cast(self.this, P)

    def change(self, by):
        with self.lock:
            self.count += by
            return self.count


def forget():
    """Let go of the oldest notifications. Their listeners go once Windows has let go of them too."""
    while len(SHOWN) > KEEP:
        toast, mark = SHOWN.pop(0)
        try:
            call(toast, 12, mark)
        except OSError:
            pass
        release(toast)
    held = {id(x) for x in LISTENERS[-1:]}  # The newest may not have been given to Windows yet.
    LISTENERS[:] = [x for x in LISTENERS if x.count > 0 or id(x) in held]


def layout(row):
    image = f"<image placement='appLogoOverride' src={quoteattr(row['image'])}/>" if row.get("image") else ""
    return ("<toast><visual><binding template='ToastGeneric'>"
            f"<text>{escape(row['title'])}</text><text>{escape(row['text'])}</text>{image}</binding></visual></toast>")


def show(row, clicked):
    toast, setting, mark = P(), ctypes.c_int(), ctypes.c_int64()
    with Used() as used:
        made, notifier = used.new(), used.new()
        with Text(XML) as name:
            ok(combase.RoActivateInstance(name, ctypes.byref(made)))
        used.append(ask(made, "xml_io"))
        with Text(layout(row)) as text:
            call(used[-1], 6, text)
        used.append(factory(MANAGER, "manager"))
        with Text(APP) as app:
            call(used[-1], 7, app, ctypes.byref(notifier))
        try:
            call(notifier, 8, ctypes.byref(setting))
        except OSError:
            pass  # Windows has no setting for a program before its first pop-up.
        if setting.value:
            raise OSError(OFF.get(setting.value, "Windows doesn't allow notifications from the hub"))
        used.append(ask(made, "xml"))
        used.append(factory(TOAST, "toast_factory"))
        call(used[-1], 6, used[-2], ctypes.byref(toast))
        LISTENERS.append(Listener(clicked))
        try:
            call(toast, 11, LISTENERS[-1].pointer, ctypes.byref(mark))
            call(notifier, 6, toast)
        except OSError:
            release(toast)
            raise
    SHOWN.append((toast, mark))
    forget()


def windows_of(user, profile):
    """The visible windows of the browser that uses this profile. Such a browser has one hidden window named after the folder."""
    user.FindWindowExW.restype, user.FindWindowExW.argtypes = P, [P, P, ctypes.c_wchar_p, ctypes.c_wchar_p]
    for name in ("GetWindowThreadProcessId", "IsWindowVisible", "GetWindowTextLengthW", "IsIconic", "ShowWindow", "SetForegroundWindow"):
        getattr(user, name).argtypes = [P, *{"GetWindowThreadProcessId": [P], "ShowWindow": [ctypes.c_int]}.get(name, [])]
    hidden = user.FindWindowExW(P(-3), None, "Chrome_MessageWindow", profile)
    if not hidden:
        return
    owner, found, window = ctypes.c_uint32(), ctypes.c_uint32(), None
    user.GetWindowThreadProcessId(hidden, ctypes.byref(owner))
    while window := user.FindWindowExW(None, window, "Chrome_WidgetWin_1", None):
        user.GetWindowThreadProcessId(window, ctypes.byref(found))
        if found.value == owner.value and user.IsWindowVisible(window) and user.GetWindowTextLengthW(window):  # Menus and tips have no title.
            yield window


def bring_forward(profile):
    """True if there is a window. Windows may refuse to put it in front. Then the page follows the click when the user turns to it,
    which is better than a second window."""
    user = ctypes.WinDLL("user32")
    for window in windows_of(user, profile):
        if user.IsIconic(window):
            user.ShowWindow(window, 9)  # SW_RESTORE
        if not user.SetForegroundWindow(window):
            user.ShowWindow(window, 6)  # SW_MINIMIZE. Windows usually allows a window to come back from there.
            user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
        return True
    return False


def close_windows(profile):
    """Close them as their own button does. The browser may still ask the user about unsaved input."""
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = [P, ctypes.c_uint, P, P]
    for window in list(windows_of(user, profile)):
        user.PostMessageW(window, 0x10, None, None)  # WM_CLOSE


def register():
    """Tell Windows the name behind the pop-ups. Without this entry it accepts them, reports no error and shows nothing.
    It is for this user only: HKEY_CURRENT_USER\\Software\\Classes\\AppUserModelId\\AICollaborator.Hub

    Python from the Microsoft Store and some AI desktop apps get a private copy of the registry that Windows doesn't look at.
    So Windows' own management service writes the entry. If that service doesn't work, the hub writes it itself."""
    icon = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "icon.png")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}  # A newer PowerShell leaves its own modules in there.
    program = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        subprocess.run([program, "-NoProfile", "-NonInteractive", "-Command", ENTRY], check=True, timeout=8,
                       env=dict(env, HUB_KEY=PLACE, HUB_NAME=NAME, HUB_ICON=icon), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PLACE) as key:
            for name, value in (("DisplayName", NAME), ("IconUri", icon)):
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def say(**row):
    with speaking:
        print(json.dumps(row), flush=True)


def main():
    global combase
    try:
        register()
    except OSError:
        pass  # It may be there from before.
    combase = ctypes.WinDLL("combase")
    for name in ("RoGetActivationFactory", "RoActivateInstance", "WindowsCreateString", "WindowsDeleteString"):
        getattr(combase, name).restype = ctypes.c_long
    combase.WindowsDeleteString.argtypes = [P]
    ok(combase.RoInitialize(1))
    for line in sys.stdin.buffer:
        row = json.loads(line)
        try:
            show(row, lambda row=row: say(id=row["id"], clicked=True, raised=bring_forward(row["profile"])))
            say(id=row["id"], shown=True)
        except Exception as exc:  # One that fails must not take the clicks on the others with it.
            say(id=row["id"], error=str(exc) if isinstance(exc, OSError) else "The pop-up did not appear")


if __name__ == "__main__":
    main()
