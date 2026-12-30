import os, sys, time, tempfile, pythoncom, win32gui
sys.path.insert(0, os.getcwd())
import wireproxy_ui as w
from win32com.propsys import propsys, pscon
from PIL import ImageGrab
exe = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
K = {n: getattr(pscon, "PKEY_AppUserModel_" + n) for n in ("ID", "RelaunchCommand", "RelaunchIconResource", "RelaunchDisplayNameResource")}
def store(h): return propsys.SHGetPropertyStoreForWindow(h, propsys.IID_IPropertyStore)
def shot(n): time.sleep(4); im = ImageGrab.grab(); im.crop((0, im.height - 48, im.width, im.height)).save(f"docs/probe-{n}.png")
def show(tag):
    for h in b._windows():
        print("PROBE", tag, win32gui.GetWindowText(h), {n: store(h).GetValue(k).GetValue() for n, k in K.items()}, flush=True)
def put(n, v):
    for h in b._windows():
        s = store(h); s.SetValue(K[n], propsys.PROPVARIANTType(v) if v is not None else propsys.PROPVARIANTType(None, pythoncom.VT_EMPTY)); s.Commit()
def fresh():
    global b
    b = w.Browser("Edge"); d = tempfile.mkdtemp()
    b.start(f'"{exe}" --proxy-server=socks5://127.0.0.1:1 --user-data-dir="{d}" --no-first-run about:blank'); time.sleep(10)
for name in ("clear-icon", "new-id"):
    fresh(); show("start"); shot(name + "-1")
    b.mark_windows(exe); shot(name + "-2")
    try:
        put("RelaunchIconResource", None) if name == "clear-icon" else put("ID", "tirlibibi17.WireproxyUI.Edge")
    except Exception as e: print("PROBE failed", name, repr(e), flush=True)
    show("changed " + name); shot(name + "-3")
    b.mark_windows(exe); shot(name + "-4"); time.sleep(5); show("later " + name)
    b._terminate(); time.sleep(3)
