"""
wireproxy_ui.py - use wireproxy with Vivaldi and Edge, from the system tray.

wireproxy (https://github.com/windtf/wireproxy) turns a WireGuard connection
into a local SOCKS5 proxy, without a network adapter or admin rights. Vivaldi
and Edge are started with command lines that use it.

  * Runs hidden with an icon in the notification area. Click it for the menu.
  * The command lines are set in "Settings...".
  * wireproxy runs without a console window. Its output goes to a log file.
  * wireproxy never outlives this app, even if the app is killed.

Requirements: Windows 10 or 11, Python 3.9+ and pywin32
Run:          pythonw wireproxy_ui.py
Settings:     %APPDATA%\\WireproxyUI\\config.json
Logs:         wireproxy.log and wireproxy_ui.log in the same folder
Updates:      checked at startup and once a day, or with "Check for updates..."
              in the menu (updater.py)
Smoke test (used by CI):  python wireproxy_ui.py --smoketest

Threads: Tk (settings window) runs in the main thread, the tray icon in its
own thread, and a worker thread starts, stops and watches the programs, so
that nothing slow ever blocks the menu.
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import winreg
from tkinter import messagebox, ttk

import pythoncom
import pywintypes
import win32api
import win32con
import win32event
import win32gui
import win32job
import win32process
from win32com.propsys import propsys

from updater import Updater

APP_NAME = "Wireproxy UI"
REPO = "tirlibibi17/wireproxy-ui"
INSTALLER_NAME = "WireproxyUI-Setup-{version}.exe"   # release file name
MUTEX_NAME = "WireproxyUI_SingleInstance"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WireproxyUI"

# wireproxy_ui_version.py is written by the release build (GitHub Actions)
try:
    from wireproxy_ui_version import __version__
except ImportError:
    __version__ = "dev"

FROZEN = getattr(sys, "frozen", False)    # packaged as an .exe (PyInstaller)
SCRIPT_PATH = sys.executable if FROZEN else os.path.abspath(__file__)
RESOURCES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

DEFAULT_CONFIG = {
    "wireproxy_command": r'"C:\vpn\wireproxy.exe" -c "C:\vpn\wireproxy.conf"',
    "vivaldi_command": r'"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe" '
                       r'--proxy-server="socks5://127.0.0.1:25344" '
                       r'--user-data-dir="%LOCALAPPDATA%\Vivaldi-VPN" '
                       r'--webrtc-ip-handling-policy=disable_non_proxied_udp',
    "edge_command": r'"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" '
                    r'--proxy-server="socks5://127.0.0.1:25344" '
                    r'--user-data-dir="%LOCALAPPDATA%\Edge-VPN"',
}
BROWSERS = {"vivaldi_command": "Vivaldi", "edge_command": "Edge"}   # setting: name

PROXY_WAIT_S = 10          # wait for wireproxy's port before starting a browser
CLOSE_WAIT_S = 10          # wait for a browser to close its windows
RESUME_MAX_AGE_S = 600     # restart wireproxy after an update, if this recent

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowExW.restype = wt.HWND
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.SetDllDirectoryW.argtypes = [wt.LPCWSTR]
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
shell32.CommandLineToArgvW.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
shell32.CommandLineToArgvW.restype = ctypes.POINTER(wt.LPWSTR)
ntdll.NtQueryInformationProcess.argtypes = [
    wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.ULONG, ctypes.POINTER(wt.ULONG)]
user32.PrivateExtractIconsW.argtypes = [
    wt.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wt.HICON),
    ctypes.c_void_p, wt.UINT, wt.UINT]
user32.PrivateExtractIconsW.restype = wt.UINT
user32.DrawIconEx.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HICON, ctypes.c_int,
                              ctypes.c_int, wt.UINT, wt.HBRUSH, wt.UINT]
user32.CreateIconIndirect.argtypes = [ctypes.c_void_p]
user32.CreateIconIndirect.restype = wt.HICON
user32.DestroyIcon.argtypes = [wt.HICON]
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.c_void_p,
                                   wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wt.UINT, wt.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------
class Paths:
    """All the files of the app, in one folder (the smoke test uses another)."""

    def __init__(self, folder):
        self.folder = folder
        self.config = os.path.join(folder, "config.json")
        self.update_state = os.path.join(folder, "update.json")
        self.resume = os.path.join(folder, "resume")    # see App.quit_for_update
        self.log = os.path.join(folder, "wireproxy_ui.log")
        self.wireproxy_log = os.path.join(folder, "wireproxy.log")


PATHS = Paths(os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "WireproxyUI"))


def log(message):
    try:
        os.makedirs(PATHS.folder, exist_ok=True)
        if os.path.exists(PATHS.log) and os.path.getsize(PATHS.log) > 512_000:
            os.replace(PATHS.log, PATHS.log + ".old")
        with open(PATHS.log, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
    except OSError:
        pass


def load_config():
    config = dict(DEFAULT_CONFIG)
    try:
        with open(PATHS.config, encoding="utf-8") as f:
            data = json.load(f)
        config.update({k: v for k, v in data.items() if k in config and isinstance(v, str)})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:   # damaged file: defaults
        log(f"could not read the settings: {exc!r}")
    return config


def save_config(config):
    os.makedirs(PATHS.folder, exist_ok=True)
    temporary = PATHS.config + ".tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    os.replace(temporary, PATHS.config)


# --------------------------------------------------------------------------
# Command lines
# --------------------------------------------------------------------------
class UserError(Exception):
    """A problem to show to the user as it is."""


def split_line(line):
    """A command line -> its arguments, by the rules of Windows."""
    if not line:
        return []                        # Windows would return our own program
    count = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(line, ctypes.byref(count))
    if not argv:
        raise UserError("The command line could not be read.")
    try:
        return [argv[i] for i in range(count.value)]
    finally:
        kernel32.LocalFree(argv)


def find_option(args, name):
    """Value of --name=value, or None."""
    for arg in args[1:]:
        if arg.startswith(f"--{name}="):
            return arg.split("=", 1)[1]
    return None


class Command:
    """A command line from the settings, ready to run."""

    def __init__(self, text):
        self.line = winreg.ExpandEnvironmentStrings(" ".join(text.split("\n")).strip())
        self.args = split_line(self.line)
        if not self.args:
            raise UserError("The command line is empty. Set it in Settings.")
        self.program = shutil.which(self.args[0])
        if not self.program:
            hint = ("" if self.line.startswith('"') or " " not in self.line else
                    "\nIf its path contains spaces, put it in double quotes.")
            raise UserError(f"Program not found: {self.args[0]}{hint}")
        self.program = os.path.abspath(self.program)
        # Relative paths in the command are relative to the program's folder
        self.folder = os.path.dirname(self.program)

    def option(self, name):
        return find_option(self.args, name)

    @property
    def profile(self):
        """Full path of the browser's profile folder, or None if unknown."""
        value = self.option("user-data-dir")
        if value:
            return os.path.normpath(os.path.join(self.folder, value))
        # Default folder: <root>\Vivaldi\Application\vivaldi.exe keeps its
        # profile in %LOCALAPPDATA%\Vivaldi\User Data
        product, last = os.path.split(self.folder)
        if last.lower() != "application":
            return None
        if os.path.exists(os.path.join(self.folder, "stp.viv")):   # standalone Vivaldi
            return os.path.join(product, "User Data")
        local = os.environ.get("LOCALAPPDATA", "")
        for root in (local, os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
            if root and product.lower().startswith(root.lower() + os.sep):
                return os.path.join(local, product[len(root) + 1:], "User Data")
        return None

    @property
    def proxy(self):
        """(host, port) of the browser's --proxy-server, or None."""
        match = re.search(r"([\w.-]+|\[[0-9a-fA-F:]+\]):(\d+)/?$",
                          self.option("proxy-server") or "")
        return (match.group(1).strip("[]"), int(match.group(2))) if match else None

    @property
    def webrtc_exposed(self):
        """True if WebRTC may reveal the real IP address, and an option would
        prevent it. Edge is left out: it ignores this option."""
        return (os.path.basename(self.program).lower() != "msedge.exe"
                and self.option("webrtc-ip-handling-policy") != "disable_non_proxied_udp")

    def start(self, **options):
        # A PyInstaller .exe passes its private DLL folder and variables on to
        # the programs it starts, which can break them: hide both.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("_PYI_", "_MEIPASS"))}
        if FROZEN:
            kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(self.line, executable=self.program, cwd=self.folder,
                                    env=env, stdin=subprocess.DEVNULL, **options)
        except OSError as exc:
            raise UserError(f"Could not start {self.program}:\n{exc}") from exc
        finally:
            if FROZEN:
                kernel32.SetDllDirectoryW(RESOURCES)


# --------------------------------------------------------------------------
# The programs (used from the worker thread only)
# --------------------------------------------------------------------------
class Wireproxy:
    def __init__(self):
        self.process = None
        # Windows ends every process of this job when its last handle closes,
        # that is when this app ends, whatever the reason.
        self.job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            self.job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            self.job, win32job.JobObjectExtendedLimitInformation, info)

    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, text):
        if self.running():
            return
        command = Command(text)
        os.makedirs(PATHS.folder, exist_ok=True)
        with open(PATHS.wireproxy_log, "wb") as output:
            self.process = command.start(stdout=output, stderr=subprocess.STDOUT,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            win32job.AssignProcessToJobObject(self.job, int(self.process._handle))
        except pywintypes.error as exc:
            log(f"wireproxy is not tied to this app: {exc}")

    def stop(self):
        if self.running():
            self.process.terminate()
            self.process.wait(5)
        self.process = None

    def failure(self):
        """Explains why wireproxy stopped by itself; forgets the process."""
        code, self.process = self.process.returncode, None
        try:
            with open(PATHS.wireproxy_log, encoding="utf-8", errors="replace") as f:
                lines = [line.strip() for line in f if line.strip()]
        except OSError:
            lines = []
        return f"wireproxy stopped (exit code {code})." + (f"\n{lines[-1][:150]}" if lines else "")


class IconInfo(ctypes.Structure):
    _fields_ = [("is_icon", wt.BOOL), ("x", wt.DWORD), ("y", wt.DWORD),
                ("mask", wt.HBITMAP), ("colour", wt.HBITMAP)]


def badged_icon(program, size):
    """The icon of a program with the green tunnel in its lower right corner."""
    icon = wt.HICON()
    if user32.PrivateExtractIconsW(program, 0, size, size, ctypes.byref(icon), None, 1, 0) != 1:
        raise OSError(f"no icon in {program}")
    small = round(size * 0.6)
    badge = win32gui.LoadImage(0, os.path.join(RESOURCES, "icons", "wireproxy_ui.ico"),
                               win32con.IMAGE_ICON, small, small, win32con.LR_LOADFROMFILE)
    header = ctypes.create_string_buffer(
        struct.pack("<IiiHHIIiiII", 40, size, -size, 1, 32, 0, 0, 0, 0, 0, 0), 44)
    bits = ctypes.c_void_p()
    dc = gdi32.CreateCompatibleDC(None)
    colour = gdi32.CreateDIBSection(dc, header, 0, ctypes.byref(bits), None, 0)
    mask = gdi32.CreateBitmap(size, size, 1, 1, bytes(((size + 15) // 16) * 2 * size))
    previous = gdi32.SelectObject(dc, colour)
    try:
        user32.DrawIconEx(dc, 0, 0, icon, size, size, 0, None, win32con.DI_NORMAL)
        user32.DrawIconEx(dc, size - small, size - small, badge, small, small, 0, None,
                          win32con.DI_NORMAL)
        gdi32.SelectObject(dc, previous)
        result = user32.CreateIconIndirect(ctypes.byref(IconInfo(True, 0, 0, mask, colour)))
    finally:
        gdi32.DeleteDC(dc)
        gdi32.DeleteObject(colour)
        gdi32.DeleteObject(mask)
        user32.DestroyIcon(icon)
        win32gui.DestroyIcon(badge)
    if not result:
        raise OSError("could not draw the icon")
    return result


# Taskbar properties of a window (propkey.h)
APP_USER_MODEL = pywintypes.IID("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
RELAUNCH_ICON, TASKBAR_GROUP, PREVENT_PINNING = ((APP_USER_MODEL, n) for n in (3, 5, 9))


class Browser:
    """Vivaldi, Edge or any other Chromium browser.

    It is recognised by its profile folder, not only as the process
    started here: it is still found after this app has been restarted."""

    ACCESS = (win32con.SYNCHRONIZE | win32con.PROCESS_TERMINATE
              | win32con.PROCESS_QUERY_LIMITED_INFORMATION)

    def __init__(self, name):
        self.name = name
        self.pid = self.handle = None
        # Read by the tray icon. tunnelled: it runs with the proxy
        self.on = self.tunnelled = False
        self.marking = True                      # put the green tunnel on its icon
        self.icons = {}                          # {ICON_BIG or ICON_SMALL: badged icon}

    @staticmethod
    def _owner_of(profile):
        """Process id of the browser that uses this profile folder, or None.

        Chromium marks a profile in use with an invisible window whose title
        is the folder's path."""
        hwnd = user32.FindWindowExW(win32con.HWND_MESSAGE, None, "Chrome_MessageWindow", profile)
        return win32process.GetWindowThreadProcessId(hwnd)[1] if hwnd else None

    def _exited(self, seconds=0):
        return (win32event.WaitForSingleObject(self.handle, int(seconds * 1000))
                == win32event.WAIT_OBJECT_0)

    def running(self, profile=None):
        if self.handle and self._exited():
            self.pid = self.handle = None
        if not self.handle and profile:
            pid = self._owner_of(profile)
            if pid:
                try:
                    self.handle = win32api.OpenProcess(self.ACCESS, False, pid)
                    self.pid = pid
                except pywintypes.error:         # it has just ended
                    pass
        return self.handle is not None

    def _command_line(self):
        """The command line of the running browser ("" if Windows refuses)."""
        class UnicodeString(ctypes.Structure):
            _fields_ = [("length", wt.USHORT), ("maximum", wt.USHORT), ("buffer", ctypes.c_void_p)]
        information, size = 60, wt.ULONG()       # ProcessCommandLineInformation
        handle = int(self.handle)
        ntdll.NtQueryInformationProcess(handle, information, None, 0, ctypes.byref(size))
        data = ctypes.create_string_buffer(size.value + 16)
        if ntdll.NtQueryInformationProcess(handle, information, data, len(data),
                                           ctypes.byref(size)) != 0:
            return ""
        text = UnicodeString.from_buffer(data)
        return ctypes.wstring_at(text.buffer, text.length // 2) if text.buffer else ""

    def uses_proxy_of(self, command):
        """True if the running browser was started with the proxy of `command`."""
        args = split_line(self._command_line())
        return all(find_option(args, name) == command.option(name)
                   for name in ("proxy-server", "proxy-pac-url"))

    def _terminate(self):
        win32api.TerminateProcess(self.handle, 0)
        self._exited(5)
        self.pid = self.handle = None

    def start(self, text):
        command = Command(text)
        if self.running(command.profile):
            if self.uses_proxy_of(command):
                return
            if self._windows():
                raise UserError(f"{self.name} is already open without the tunnel. "
                                "Close it, then start it again from here.")
            # No window: a background process that would take over the new
            # one and ignore the proxy
            log(f"ending a background process of {self.name}")
            self._terminate()
        process = command.start(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pid = process.pid
        self.handle = win32api.OpenProcess(self.ACCESS, False, process.pid)
        if not command.profile:
            if self._exited(3):
                raise UserError(f"{self.name} may not use the tunnel. Add --user-data-dir to its "
                                "command line in Settings.")
            return
        # The process started here may hand over to another one (after an
        # update of the browser, for example): what counts is who gets the profile
        deadline = time.monotonic() + 15
        while not self._owner_of(command.profile) and time.monotonic() < deadline:
            time.sleep(0.2)
        if not self.running(command.profile):
            raise UserError(f"{self.name} closed just after it started.")
        if not self.uses_proxy_of(command):
            raise UserError(f"{self.name} opened WITHOUT the tunnel. Close it, then try again.")

    def _windows(self):
        found = []

        def visit(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd)
                    and win32process.GetWindowThreadProcessId(hwnd)[1] == self.pid):
                found.append(hwnd)
            return True
        win32gui.EnumWindows(visit, None)
        return found

    def mark_windows(self, program):
        """Puts the green tunnel on the windows' icons (taskbar, Alt+Tab)."""
        if not self.icons:
            self.icons = {
                kind: badged_icon(program, win32api.GetSystemMetrics(metric))
                for kind, metric in ((win32con.ICON_BIG, win32con.SM_CXICON),
                                     (win32con.ICON_SMALL, win32con.SM_CXSMICON))}
        for kind, icon in self.icons.items():
            self._set_icon(kind, icon)
        for hwnd in self._windows():
            try:
                self._leave_taskbar_group(hwnd)
            except pywintypes.com_error:         # closed in the meantime
                pass

    def _leave_taskbar_group(self, hwnd):
        """Edge gives the taskbar its own icon, which hides ours: remove it.

        The taskbar notices only if the window changes group. In its own group
        the window must not be pinned: the pin would start a normal Edge."""
        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        if not store.GetValue(RELAUNCH_ICON).GetValue():
            return
        store.SetValue(PREVENT_PINNING, propsys.PROPVARIANTType(True, pythoncom.VT_BOOL))
        store.SetValue(RELAUNCH_ICON, propsys.PROPVARIANTType(None, pythoncom.VT_EMPTY))
        store.SetValue(TASKBAR_GROUP,
                       propsys.PROPVARIANTType(f"tirlibibi17.WireproxyUI.{self.name}"))
        store.Commit()

    def _set_icon(self, kind, icon):
        for hwnd in self._windows():
            try:
                _, current = win32gui.SendMessageTimeout(
                    hwnd, win32con.WM_GETICON, kind, 0, win32con.SMTO_ABORTIFHUNG, 500)
                if current != icon:
                    win32gui.SendMessageTimeout(hwnd, win32con.WM_SETICON, kind, icon,
                                                win32con.SMTO_ABORTIFHUNG, 500)
            except pywintypes.error:             # closed, or busy: next time
                pass

    def stop(self, profile=None):
        """Closes the windows as the user would, so that the session is saved."""
        if not self.running(profile):
            return
        for hwnd in self._windows():
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except pywintypes.error:             # closed in the meantime
                pass
        if not self._exited(CLOSE_WAIT_S):
            if self._windows():
                raise UserError(f"{self.name} is still open. It may be asking for a confirmation.")
            self._terminate()                    # only a background process is left
        self.pid = self.handle = None


# --------------------------------------------------------------------------
# Worker thread
# --------------------------------------------------------------------------
class Worker(threading.Thread):
    """Runs the actions one after the other and watches the programs."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.actions = queue.Queue()
        self.wireproxy = Wireproxy()
        self.wireproxy_on = False          # read by the tray icon
        self.browsers = {setting: Browser(name) for setting, name in BROWSERS.items()}
        self.warned = set()                # browsers whose WebRTC warning was shown

    def do(self, action, *args):
        self.actions.put((action, args))

    def run(self):
        pythoncom.CoInitialize()           # for the taskbar properties
        while True:
            try:
                action = self.actions.get(timeout=1)
            except queue.Empty:
                action = None
            try:
                if action:
                    name, args = action
                    log(" ".join((name, *args)))
                    getattr(self, name)(*args)
            except UserError as exc:
                self.app.notify(str(exc))
            except Exception:
                log("error:\n" + traceback.format_exc())
                self.app.notify("Something went wrong. See wireproxy_ui.log.")
            try:
                self.refresh()
            except Exception:
                log("error:\n" + traceback.format_exc())

    def refresh(self):
        if self.wireproxy.process and not self.wireproxy.running():
            self.app.notify(self.wireproxy.failure())
        changed = self.wireproxy.running() != self.wireproxy_on
        self.wireproxy_on = self.wireproxy.running()
        for setting, browser in self.browsers.items():
            command = self.command(setting)
            on = browser.running(command and command.profile)
            tunnelled = bool(on and command and browser.uses_proxy_of(command))
            if browser.tunnelled and on and not tunnelled:
                self.app.notify(f"{browser.name} no longer uses the tunnel.")
            if tunnelled and browser.marking:
                try:
                    browser.mark_windows(command.program)
                except OSError as exc:
                    log(f"could not mark the icon of {browser.name}: {exc}")
                    browser.marking = False
            changed |= (on, tunnelled) != (browser.on, browser.tunnelled)
            browser.on, browser.tunnelled = on, tunnelled
        if changed:
            self.app.tray.refresh()

    def command(self, setting):
        """The command line of a browser, or None if it cannot be used."""
        try:
            return Command(self.app.config[setting])
        except UserError:
            return None

    # ----- actions --------------------------------------------------------
    def start_wireproxy(self):
        self.wireproxy.start(self.app.config["wireproxy_command"])

    def stop_wireproxy(self):
        self.wireproxy.stop()

    def start_browser(self, setting):
        """Starts wireproxy too if needed, and waits until it answers."""
        browser, text = self.browsers[setting], self.app.config[setting]
        command = Command(text)
        self.start_wireproxy()
        deadline = time.monotonic() + PROXY_WAIT_S
        while command.proxy:               # unknown with a PAC file: don't wait
            if not self.wireproxy.running():
                return                     # refresh() tells why
            try:
                socket.create_connection(command.proxy, timeout=0.5).close()
                break
            except OSError:
                if time.monotonic() > deadline:
                    host, port = command.proxy
                    raise UserError(
                        f"wireproxy does not answer on {host}:{port}, so {browser.name} was not "
                        "started. Check that this address matches BindAddress in the "
                        "wireproxy configuration.") from None
                time.sleep(0.2)
        browser.start(text)
        if command.webrtc_exposed and setting not in self.warned:
            self.warned.add(setting)
            self.app.notify(f"{browser.name} can reveal your real IP address through WebRTC. Add "
                            "this to its command line in Settings:\n"
                            "--webrtc-ip-handling-policy=disable_non_proxied_udp")

    def stop_browser(self, setting):
        command = self.command(setting)
        self.browsers[setting].stop(command and command.profile)

    def stop_all(self):
        self.refresh()
        still_open = []
        for setting, browser in self.browsers.items():
            # Opened without the tunnel: not ours, leave it open
            if browser.tunnelled or (browser.on and not self.command(setting)):
                try:
                    self.stop_browser(setting)
                except UserError as exc:
                    still_open.append(str(exc))
        if still_open:                     # it still needs wireproxy
            raise UserError("\n".join(still_open))
        self.stop_wireproxy()

    def quit(self):
        self.stop_all()                    # a browser still open: don't quit
        self.app.call(self.app.close)

    def quit_for_update(self):
        self.stop_wireproxy()              # the browsers stay open meanwhile
        self.app.call(self.app.close)


# --------------------------------------------------------------------------
# Tray icon
# --------------------------------------------------------------------------
class Tray(threading.Thread):
    WM_TRAY = win32con.WM_APP + 1
    WM_STOP = win32con.WM_APP + 2
    ID = 1

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.hwnd = None
        self.ready = threading.Event()

    def run(self):
        try:
            self.taskbar_created = win32gui.RegisterWindowMessage("TaskbarCreated")
            wc = win32gui.WNDCLASS()
            wc.lpszClassName = "WireproxyUITray"
            wc.lpfnWndProc = self.wndproc
            wc.hInstance = win32api.GetModuleHandle(None)
            win32gui.RegisterClass(wc)
            self.icons = {on: self.load_icon(name) for on, name in
                          ((True, "wireproxy_ui.ico"), (False, "stopped.ico"))}
            self.hwnd = win32gui.CreateWindow(wc.lpszClassName, APP_NAME, 0, 0, 0, 0, 0,
                                              0, 0, wc.hInstance, None)
            self.add()
        except Exception:
            self.app.fail("error in the tray icon:\n" + traceback.format_exc())
            return
        finally:
            self.ready.set()
        win32gui.PumpMessages()

    @staticmethod
    def load_icon(name):
        return win32gui.LoadImage(
            0, os.path.join(RESOURCES, "icons", name), win32con.IMAGE_ICON,
            win32api.GetSystemMetrics(win32con.SM_CXSMICON),
            win32api.GetSystemMetrics(win32con.SM_CYSMICON), win32con.LR_LOADFROMFILE)

    def browsers(self):
        """The browsers to show: those with a command line, or open."""
        return {setting: browser for setting, browser in self.app.worker.browsers.items()
                if self.app.config[setting].strip() or browser.on}

    def data(self):
        worker = self.app.worker
        lines = [APP_NAME, f"wireproxy: {'running' if worker.wireproxy_on else 'stopped'}"]
        for browser in self.browsers().values():
            state = ("running" if browser.tunnelled else
                     "open without the tunnel" if browser.on else "stopped")
            lines.append(f"{browser.name}: {state}")
        tip = "\n".join(lines)
        return (self.hwnd, self.ID,
                win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
                self.WM_TRAY, self.icons[worker.wireproxy_on], tip)

    def add(self):
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, self.data())
        except win32gui.error as exc:      # taskbar not ready: TaskbarCreated retries
            log(f"could not add the tray icon yet: {exc}")

    def refresh(self):
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, self.data())
        except win32gui.error as exc:
            log(f"could not update the tray icon: {exc}")

    def notify(self, text):
        hwnd, uid, flags, message, icon, tip = self.data()
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, (
                hwnd, uid, flags | win32gui.NIF_INFO, message, icon, tip,
                text[:250], 10000, APP_NAME, win32gui.NIIF_WARNING))
        except win32gui.error as exc:
            log(f"could not show the notification: {exc}")

    def stop(self):
        win32gui.PostMessage(self.hwnd, self.WM_STOP, 0, 0)

    def wndproc(self, hwnd, message, wparam, lparam):
        try:
            if message == self.WM_TRAY:
                if lparam in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP):
                    self.show_menu()
                return 0
            if message == self.taskbar_created:        # Explorer has restarted
                self.add()
                return 0
            if message == self.WM_STOP:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, self.ID))
                win32gui.PostQuitMessage(0)
                return 0
        except Exception:
            self.app.fail("error in the tray icon:\n" + traceback.format_exc())
        return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

    def menu_items(self):
        """[(text, action, ticked)], None for a separator."""
        app, worker = self.app, self.app.worker

        def action(*name):
            return lambda: worker.do(*name)

        def toggle(label, on, *target):
            verb = "Stop" if on else "Start"
            return f"{verb} {label}", action(f"{verb.lower()}_{target[0]}", *target[1:]), False
        return [
            *(toggle(browser.name, browser.on, "browser", setting)
              for setting, browser in self.browsers().items()),
            toggle("wireproxy", worker.wireproxy_on, "wireproxy"),
            ("Stop everything", action("stop_all"), False),
            None,
            ("Settings...", lambda: app.call(app.show_settings), False),
            ("Open wireproxy log", app.open_log, False),
            ("Start with Windows", app.toggle_autostart, autostart_enabled()),
            (f"Check for updates...  ({__version__})", app.updater.check_in_background, False),
            None,
            ("Quit", action("quit"), False),
        ]

    def show_menu(self):
        items = self.menu_items()
        menu = win32gui.CreatePopupMenu()
        for number, item in enumerate(items, 1):
            if item is None:
                win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            else:
                flags = win32con.MF_STRING | (win32con.MF_CHECKED if item[2] else 0)
                win32gui.AppendMenu(menu, flags, number, item[0])
        try:
            win32gui.SetForegroundWindow(self.hwnd)    # so a click elsewhere closes it
        except win32gui.error:
            pass
        x, y = win32gui.GetCursorPos()
        chosen = win32gui.TrackPopupMenu(
            menu, win32con.TPM_RETURNCMD | win32con.TPM_NONOTIFY, x, y, 0, self.hwnd, None)
        win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
        win32gui.DestroyMenu(menu)
        if chosen:
            items[chosen - 1][1]()


# --------------------------------------------------------------------------
# Start with Windows
# --------------------------------------------------------------------------
def autostart_command():
    if FROZEN:
        return f'"{SCRIPT_PATH}"'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pythonw if os.path.exists(pythonw) else sys.executable}" "{SCRIPT_PATH}"'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, RUN_VALUE)[0])
    except OSError:
        return False


def set_autostart(enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
        else:
            winreg.DeleteValue(key, RUN_VALUE)


# --------------------------------------------------------------------------
# Settings window
# --------------------------------------------------------------------------
class SettingsWindow:
    FIELDS = (
        ("wireproxy_command", "wireproxy command line",
         "Without -d (daemon mode): Wireproxy UI already runs it in the background."),
        ("vivaldi_command", "Vivaldi command line",
         "--webrtc-ip-handling-policy=disable_non_proxied_udp stops WebRTC from revealing "
         "your real IP address."),
        ("edge_command", "Edge command line",
         "Edge ignores that option, so web pages can find your real IP address through "
         "WebRTC. Use Vivaldi when it must stay hidden."),
    )

    def __init__(self, app):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title(f"{APP_NAME} settings")
        self.window.minsize(480, 0)
        self.window.columnconfigure(0, weight=1)
        frame = ttk.Frame(self.window, padding=14)
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)
        self.texts = {}
        for key, label, hint in self.FIELDS:
            row = frame.grid_size()[1]
            ttk.Label(frame, text=label, font=("Segoe UI", 10, "bold")).grid(row=row, sticky="w")
            text = tk.Text(frame, height=4, width=78, wrap="word", font=("Consolas", 10),
                           undo=True, padx=6, pady=4)
            text.insert("1.0", app.config[key])
            text.edit_reset()
            text.bind("<Tab>", self.next_field)
            text.grid(row=row + 1, sticky="nsew", pady=(4, 2))
            frame.rowconfigure(row + 1, weight=1)
            ttk.Label(frame, text=hint, foreground="#555", wraplength=560).grid(
                row=row + 2, sticky="w", pady=(0, 10))
            self.texts[key] = text
        ttk.Label(frame, foreground="#555", wraplength=560, text=(
            "--proxy-server must match BindAddress in the wireproxy configuration. "
            "--user-data-dir gives the tunnel its own profile: without it, close the browser "
            "before you start it here. Leave a browser's command line empty to hide it. "
            "Changes apply the next time each program starts.")).grid(sticky="w", pady=(0, 14))
        buttons = ttk.Frame(frame)
        buttons.grid(sticky="e")
        ttk.Button(buttons, text="Save", command=self.save).grid(row=0, column=0, padx=8)
        ttk.Button(buttons, text="Cancel", command=self.close).grid(row=0, column=1)
        self.window.bind("<Escape>", lambda event: self.close())
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.raise_()

    @staticmethod
    def next_field(event):
        event.widget.tk_focusNext().focus()
        return "break"

    def raise_(self):
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()

    def close(self):
        self.window.destroy()
        self.app.settings = None

    def values(self):
        return {key: " ".join(text.get("1.0", "end").split("\n")).strip()
                for key, text in self.texts.items()}

    @staticmethod
    def problems(values):
        found = []
        for key, name in {"wireproxy_command": "wireproxy", **BROWSERS}.items():
            if key in BROWSERS and not values[key]:
                continue                       # not used
            try:
                command = Command(values[key])
            except UserError as exc:
                found.append(f"{name}: {exc}")
                continue
            if key == "wireproxy_command":
                if {"-d", "--daemon"} & set(command.args):
                    found.append("wireproxy: with -d, Wireproxy UI cannot stop it.")
                continue
            if not (command.option("proxy-server") or command.option("proxy-pac-url")):
                found.append(f"{name}: there is no --proxy-server=..., so it will not "
                             "use the tunnel.")
            if command.webrtc_exposed:
                found.append(f"{name}: without --webrtc-ip-handling-policy="
                             "disable_non_proxied_udp, web pages can find your real IP address.")
        return found

    def save(self):
        values = self.values()
        problems = self.problems(values)
        if problems and not messagebox.askyesno(
                APP_NAME, "\n\n".join(problems) + "\n\nSave anyway?",
                icon="warning", parent=self.window):
            return
        try:
            save_config(values)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the settings:\n{exc}",
                                 parent=self.window)
            return
        self.app.config = values
        self.close()


# --------------------------------------------------------------------------
# The app
# --------------------------------------------------------------------------
class App:
    def __init__(self, smoke=False):
        self.smoke = smoke
        self.errors = []                       # smoke test only
        self.notifications = []
        self.calls = queue.Queue()             # work for the Tk thread
        first_run = not os.path.exists(PATHS.config)
        self.config = load_config()
        self.settings = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = lambda *exc: self.fail(
            "error:\n" + "".join(traceback.format_exception(*exc)))
        self.root.iconbitmap(default=os.path.join(RESOURCES, "icons", "wireproxy_ui.ico"))

        self.updater = Updater(APP_NAME, REPO, __version__, INSTALLER_NAME,
                               PATHS.update_state, self.quit_for_update, log)
        self.worker = Worker(self)
        self.tray = Tray(self)
        self.tray.start()
        self.tray.ready.wait(10)
        self.worker.start()
        if self.take_resume():
            self.worker.do("start_wireproxy")
        if not smoke:                          # no network calls in CI
            self.updater.start_daily_check(on_start=True)
            if first_run:
                self.show_settings()
        self.root.after(100, self.poll)

    def call(self, function):
        """Runs function in the Tk thread."""
        self.calls.put(function)

    def poll(self):
        self.root.after(100, self.poll)
        while not self.calls.empty():
            self.calls.get()()

    def fail(self, message):
        log(message)
        self.errors.append(message)

    def notify(self, text):
        log("notification: " + text)
        self.notifications.append(text)
        self.tray.notify(text)

    def show_settings(self):
        if self.settings:
            self.settings.raise_()
        else:
            self.settings = SettingsWindow(self)

    def open_log(self):
        if os.path.exists(PATHS.wireproxy_log):
            os.startfile(PATHS.wireproxy_log)
        else:
            self.notify("There is no log yet: wireproxy has not been started.")

    def toggle_autostart(self):
        try:
            set_autostart(not autostart_enabled())
        except OSError as exc:
            self.notify(f"Could not change the startup setting: {exc}")

    # ----- updates --------------------------------------------------------
    def quit_for_update(self):
        """Called by the updater once the installer is running.

        The installer starts the app again. If wireproxy is running now, a
        small file asks the new version to start it again."""
        if self.worker.wireproxy_on:
            try:
                open(PATHS.resume, "w").close()
            except OSError as exc:
                log(f"wireproxy will not restart by itself: {exc}")
        self.worker.do("quit_for_update")

    @staticmethod
    def take_resume():
        try:
            age = time.time() - os.path.getmtime(PATHS.resume)
            os.remove(PATHS.resume)
        except OSError:
            return False
        return age < RESUME_MAX_AGE_S

    def close(self):
        self.tray.stop()
        self.tray.join(3)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def set_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def main():
    set_dpi_awareness()
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:         # ERROR_ALREADY_EXISTS
        win32api.MessageBox(0, f"{APP_NAME} is already running: look for its icon near the clock.",
                            APP_NAME, win32con.MB_ICONINFORMATION)
        return
    try:
        App().run()
    except Exception:
        log("fatal error:\n" + traceback.format_exc())
        raise
    finally:
        kernel32.CloseHandle(mutex)


# --------------------------------------------------------------------------
# Smoke test: the real app with a stand-in for wireproxy and real browsers
# --------------------------------------------------------------------------
def smoketest(python, browser, edge):
    """Exit code 0 = OK; otherwise see smoketest-errors.txt."""
    global PATHS
    import tempfile
    folder = tempfile.mkdtemp(prefix="wireproxy ui ")
    here = os.getcwd()
    PATHS = Paths(folder)
    fake = os.path.join(here, "tests", "fake_wireproxy.py")
    profile = os.path.join(folder, "profile")
    good = {
        "wireproxy_command": f'"{python}" "{fake}" 25399',
        "vivaldi_command": f'"{browser}" --proxy-server="socks5://127.0.0.1:25399" '
                           f'--user-data-dir="{profile}" --no-first-run '
                           "--webrtc-ip-handling-policy=disable_non_proxied_udp "
                           "--no-default-browser-check about:blank",
        "edge_command": f'"{edge}" --proxy-server="socks5://127.0.0.1:25399" '
                        f'--user-data-dir="{folder}\\edge" --no-first-run about:blank',
    }
    save_config(good)
    open(PATHS.resume, "w").close()            # as after an update

    def prepare(user_data):
        """New profile where Vivaldi closes without its "Confirm exit" dialog."""
        path = os.path.join(user_data, "Default", "Preferences")
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"vivaldi": {"system": {"show_exit_confirmation_dialog": False}}}, f)
    prepare(profile)
    set_dpi_awareness()
    app = App(smoke=True)
    worker = app.worker
    vivaldi, edge_browser = worker.browsers.values()

    def wait(what, condition, seconds=30):
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > deadline:
                raise RuntimeError(f"timeout: {what}; notifications: {app.notifications}")
            time.sleep(0.1)

    def is_state(wireproxy, browser_on):
        return lambda: (worker.wireproxy_on, vivaldi.on) == (wireproxy, browser_on)

    def in_tk(function):
        done, box = threading.Event(), []

        def run():
            try:
                box.append((function(), None))
            except Exception as exc:
                box.append((None, exc))
            done.set()
        app.call(run)
        if not done.wait(20):
            raise RuntimeError("the Tk thread does not answer")
        value, error = box[0]
        if error:
            raise error
        return value

    def main_profile():
        """Without --user-data-dir."""
        main = good["vivaldi_command"].replace(f'--user-data-dir="{profile}" ', "")
        prepare(Command(main).profile)
        app.config = dict(good, vivaldi_command=main)
        worker.do("start_browser", "vivaldi_command")
        wait("main profile in the tunnel", lambda: worker.wireproxy_on and vivaldi.tunnelled)
        wait("browser window", lambda: vivaldi._windows())
        worker.do("stop_all")
        wait("main profile stopped", is_state(False, False))
        if app.notifications:
            raise RuntimeError(f"unexpected notifications: {app.notifications}")
        subprocess.Popen([browser, "--no-first-run", "about:blank"])
        wait("browser opened outside", lambda: vivaldi.on and not vivaldi.tunnelled)
        wait("browser window", lambda: vivaldi._windows())
        worker.do("start_browser", "vivaldi_command")
        wait("warning", lambda: any("already open" in n for n in app.notifications))
        worker.do("stop_all")
        wait("only wireproxy stopped", is_state(False, True))
        worker.do("stop_browser", "vivaldi_command")
        wait("browser stopped", is_state(False, False))

    def both_browsers():
        worker.do("start_browser", "vivaldi_command")
        worker.do("start_browser", "edge_command")
        wait("both browsers in the tunnel", lambda: vivaldi.tunnelled and edge_browser.tunnelled)
        wait("green tunnel on Edge's icon", lambda: edge_browser._windows() and all(
            win32gui.SendMessage(hwnd, win32con.WM_GETICON, win32con.ICON_BIG, 0)
            == edge_browser.icons.get(win32con.ICON_BIG) for hwnd in edge_browser._windows()))
        if any(propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
               .GetValue(RELAUNCH_ICON).GetValue() for hwnd in edge_browser._windows()):
            raise RuntimeError("Edge's own icon hides the green tunnel")
        time.sleep(3)
        screenshot([0, 40, 9999, 9999], "smoketest-desktop.png")
        worker.do("stop_browser", "edge_command")
        wait("only Edge stopped", lambda: not edge_browser.on and vivaldi.tunnelled)
        worker.do("start_browser", "edge_command")
        wait("Edge again", lambda: edge_browser.tunnelled and edge_browser._windows())
        worker.do("stop_all")
        wait("everything stopped", lambda: not (
            vivaldi.on or edge_browser.on or worker.wireproxy_on), 45)
        if app.notifications:
            raise RuntimeError(f"unexpected notifications: {app.notifications}")

    def scenario():
        wait("resume after an update", is_state(True, False))
        worker.do("stop_all")
        wait("stop wireproxy", is_state(False, False))

        worker.do("start_browser", "vivaldi_command")
        wait("start both", is_state(True, True))
        wait("browser profile found", lambda: Browser._owner_of(profile) == vivaldi.pid)
        wait("browser window", lambda: vivaldi._windows())
        with open(PATHS.wireproxy_log) as f:
            if "listening" not in f.read():
                raise RuntimeError("wireproxy's output is not in the log")
        wait("green tunnel on the browser's icon", lambda: vivaldi.icons and all(
            win32gui.SendMessage(hwnd, win32con.WM_GETICON, win32con.ICON_BIG, 0)
            == vivaldi.icons[win32con.ICON_BIG] for hwnd in vivaldi._windows()))
        if not Browser("new").running(profile):     # as after a restart of this app
            raise RuntimeError("a new instance does not find the browser")
        worker.do("stop_all")
        wait("stop both", is_state(False, False))
        if Browser._owner_of(profile):
            raise RuntimeError("the browser is still running")
        if app.notifications:
            raise RuntimeError(f"unexpected notifications: {app.notifications}")

        both_browsers()
        if os.environ.get("CI"):               # not with a developer's own browser
            main_profile()

        # Without the WebRTC option: one warning
        app.notifications.clear()
        app.config = dict(good, vivaldi_command=good["vivaldi_command"].replace("--webrtc", "--x"))
        for _ in range(2):
            worker.do("start_browser", "vivaldi_command")
            wait("start without the WebRTC option", is_state(True, True))
            wait("browser window", lambda: vivaldi._windows())
            worker.do("stop_all")
            wait("stop again", is_state(False, False))
        if len(app.notifications) != 1 or "WebRTC" not in app.notifications[0]:
            raise RuntimeError(f"wrong WebRTC warning: {app.notifications}")

        # wireproxy fails: Vivaldi must not start, and the reason is shown
        app.config = dict(good, wireproxy_command=f'"{python}" "{fake}" fail')
        worker.do("start_browser", "vivaldi_command")
        wait("failure shown", lambda: any("bad configuration" in n for n in app.notifications))
        if vivaldi.on:
            raise RuntimeError("Vivaldi started without the tunnel")
        app.config = dict(good, wireproxy_command="C:\\no such\\wireproxy.exe -c x")
        worker.do("start_wireproxy")
        wait("missing program", lambda: any("double quotes" in n for n in app.notifications))

        # Settings window
        app.config = good
        in_tk(app.show_settings)
        time.sleep(1)
        screenshot(in_tk(lambda: [f() for f in (
            app.settings.window.winfo_rootx, app.settings.window.winfo_rooty,
            app.settings.window.winfo_width, app.settings.window.winfo_height)]))
        if in_tk(lambda: app.settings.problems(app.settings.values())):
            raise RuntimeError("valid settings are reported as wrong")
        in_tk(lambda: app.settings.texts["wireproxy_command"].insert("end", "\n--extra"))
        in_tk(app.settings.save)
        if load_config()["wireproxy_command"] != good["wireproxy_command"] + " --extra":
            raise RuntimeError(f"wrong settings saved: {load_config()}")
        if len(SettingsWindow.problems({"wireproxy_command": f'"{python}" -d',
                                        "vivaldi_command": f'"{browser}"',
                                        "edge_command": ""})) != 3:
            raise RuntimeError("wrong settings are not reported")

        labels = [item[0] for item in app.tray.menu_items() if item]
        if labels[:4] != ["Start Vivaldi", "Start Edge", "Start wireproxy", "Stop everything"]:
            raise RuntimeError(f"wrong menu: {labels}")
        app.config = dict(good, edge_command="")
        if any("Edge" in item[0] for item in app.tray.menu_items() if item):
            raise RuntimeError("Edge is in the menu without a command line")
        if not app.tray.is_alive():
            raise RuntimeError("the tray icon is not working")

        # Update while everything runs: only wireproxy stops
        app.config = good
        worker.do("start_browser", "vivaldi_command")
        wait("start again", is_state(True, True))
        wait("browser window", lambda: vivaldi._windows())
        pid = vivaldi.pid
        app.quit_for_update()
        app.tray.join(20)
        if worker.wireproxy.running() or not vivaldi.running(profile):
            raise RuntimeError("wrong state after quitting for an update")
        if not App.take_resume():
            raise RuntimeError("wireproxy would not restart after the update")
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, check=False)

    def screenshot(box, name="smoketest-settings.png"):
        try:
            from PIL import ImageGrab          # not in the .exe
        except ImportError:
            return
        x, y, width, height = box
        image = ImageGrab.grab()
        image.crop((x, y - 40, min(x + width, image.width), min(y + height, image.height))).save(
            os.path.join(here, name))

    def run():
        try:
            scenario()
        except Exception:
            app.errors.append(traceback.format_exc())
            app.call(app.close)

    threading.Thread(target=run, daemon=True).start()
    app.run()
    time.sleep(1)                              # let the scenario finish its checks
    for thread in threading.enumerate():
        if thread.name.endswith("(run)"):
            thread.join(20)
    if app.errors:
        with open(PATHS.log, encoding="utf-8") as f:
            app.errors.append(f.read())
        with open(os.path.join(here, "smoketest-errors.txt"), "w", encoding="utf-8") as f:
            f.write("\n\n".join(app.errors))
        return 1
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--smoketest"]:       # --smoketest <python> <vivaldi> <edge>
        try:
            code = smoketest(*sys.argv[2:5])
        except Exception:
            with open("smoketest-errors.txt", "w", encoding="utf-8") as errors:
                errors.write(traceback.format_exc())
            code = 1
        sys.exit(code)
    main()
