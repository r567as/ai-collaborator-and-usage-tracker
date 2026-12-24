"""Shows Windows notifications and says which one was clicked. core/popup.py starts it as a program of its own.

It reads one JSON object per line: {"id", "title", "text", "image", "profile"}. It writes {"id", "shown"}, {"id", "error"} or
{"id", "clicked", "raised"}. After a click it brings the hub's window to the front, if there is one. It ends when its input ends. Notifications stay in the notification centre after that.

Python has no built-in way to call this part of Windows, so the few functions are called by their position in each
interface. The numbers come from windows.ui.notifications.idl and windows.data.xml.dom.idl in the Windows SDK."""
import ctypes
import json
import sys
import threading
import uuid
from xml.sax.saxutils import escape, quoteattr

APP = "AI Collaborator"  # Windows shows this name above the notification.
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
KEEP = []  # Windows holds pointers to these.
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


def listener(action):
    """An object with the four functions Windows needs to report a click."""
    wanted = {bytes(guid(n)) for n in ("clicked", "unknown", "agile")}

    def query(this, name, out):
        good = ctypes.string_at(name, 16) in wanted
        ctypes.cast(out, ctypes.POINTER(P))[0] = this if good else None
        return 0 if good else -2147467262  # E_NOINTERFACE

    def invoke(*_):
        action()
        return 0
    kinds = [ctypes.WINFUNCTYPE(ctypes.c_long, P, P, P), ctypes.WINFUNCTYPE(ctypes.c_ulong, P),
             ctypes.WINFUNCTYPE(ctypes.c_ulong, P), ctypes.WINFUNCTYPE(ctypes.c_long, P, P, P)]
    functions = [kind(f) for kind, f in zip(kinds, (query, lambda _: 1, lambda _: 1, invoke))]
    table = (P * 4)(*[ctypes.cast(f, P) for f in functions])
    this = (P * 1)(ctypes.addressof(table))
    KEEP.append((functions, table, this))
    return ctypes.cast(this, P)


def layout(row):
    image = f"<image placement='appLogoOverride' src={quoteattr(row['image'])}/>" if row.get("image") else ""
    return ("<toast><visual><binding template='ToastGeneric'>"
            f"<text>{escape(row['title'])}</text><text>{escape(row['text'])}</text>{image}</binding></visual></toast>")


def show(row, clicked):
    made = P()
    with Text(XML) as name:
        ok(combase.RoActivateInstance(name, ctypes.byref(made)))
    with Text(layout(row)) as text:
        call(ask(made, "xml_io"), 6, text)
    toast, notifier, setting, mark = P(), P(), ctypes.c_int(), ctypes.c_int64()
    call(factory(TOAST, "toast_factory"), 6, ask(made, "xml"), ctypes.byref(toast))
    with Text(APP) as app:
        call(factory(MANAGER, "manager"), 7, app, ctypes.byref(notifier))
    call(notifier, 8, ctypes.byref(setting))
    if setting.value:
        raise OSError(OFF.get(setting.value, "Windows doesn't allow notifications from the hub"))
    call(toast, 11, listener(clicked), ctypes.byref(mark))
    call(notifier, 6, toast)
    KEEP.append((toast, notifier))


def bring_forward(profile):
    """The window of the browser that uses this profile. Such a browser has one hidden window named after the folder."""
    user = ctypes.WinDLL("user32")
    user.FindWindowExW.restype, user.FindWindowExW.argtypes = P, [P, P, ctypes.c_wchar_p, ctypes.c_wchar_p]
    for name in ("GetWindowThreadProcessId", "IsWindowVisible", "IsIconic", "ShowWindow", "SetForegroundWindow"):
        getattr(user, name).argtypes = [P, *{"GetWindowThreadProcessId": [P], "ShowWindow": [ctypes.c_int]}.get(name, [])]
    hidden = user.FindWindowExW(P(-3), None, "Chrome_MessageWindow", profile)
    if not hidden:
        return False
    owner, found, window = ctypes.c_uint32(), ctypes.c_uint32(), None
    user.GetWindowThreadProcessId(hidden, ctypes.byref(owner))
    while window := user.FindWindowExW(None, window, "Chrome_WidgetWin_1", None):
        user.GetWindowThreadProcessId(window, ctypes.byref(found))
        if found.value == owner.value and user.IsWindowVisible(window):
            if user.IsIconic(window):
                user.ShowWindow(window, 9)  # SW_RESTORE
            user.SetForegroundWindow(window)
            return True
    return False


def say(**row):
    with speaking:
        print(json.dumps(row), flush=True)


def main():
    global combase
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
        except OSError as exc:
            say(id=row["id"], error=str(exc))


if __name__ == "__main__":
    main()
