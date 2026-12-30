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

ico = os.path.abspath("docs/edge-badge.ico"); w.save_badged_icon(exe, ico)
def go(name, steps):
    fresh()
    try:
        for f in steps: f()
    except Exception as e: print("PROBE failed", name, repr(e), flush=True)
    show(name); shot(name); b._terminate(); time.sleep(3)
icon = lambda: put("RelaunchIconResource", ico + ",0")
newid = lambda: put("ID", "tirlibibi17.WireproxyUI.Edge" + str(time.time()))
go("a-icon", [icon])
go("b-icon-id", [icon, newid])
go("c-clear-id-seticon", [lambda: put("RelaunchIconResource", None), newid, lambda: b.mark_windows(exe)])
go("d-noid", [lambda: put("RelaunchIconResource", None), lambda: put("RelaunchCommand", None), lambda: put("RelaunchDisplayNameResource", None), lambda: put("ID", None), lambda: b.mark_windows(exe)])
