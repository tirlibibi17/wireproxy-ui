# Wireproxy UI

A Windows tray app that starts and stops
[wireproxy](https://github.com/windtf/wireproxy), Vivaldi and Edge, to browse
through a WireGuard VPN without a network adapter or admin rights.

![icon](docs/icon_preview.png)

wireproxy connects to your WireGuard server and offers the connection as a
local SOCKS5 proxy. The browsers are started with command lines that use this
proxy. The rest of the PC keeps its normal connection.

## Features

- **Tray icon**: green while wireproxy runs, grey otherwise. Click it for the
  menu.
- **Start and stop** Vivaldi, Edge and wireproxy separately, or stop everything
  at once. Starting a browser starts wireproxy first if needed, and waits until
  it accepts connections. If wireproxy fails, the browser does not start.
- **Recognisable browsers**: a browser that uses the tunnel has a small green
  tunnel on its taskbar icon, so you can tell it from your normal one.
- **Configurable command lines** for all programs.
- **No console window**: wireproxy's output goes to a log file, one click away
  in the menu. A notification tells you if wireproxy stops by itself.
- **Nothing left behind**: wireproxy stops with this app, even if the app
  crashes.
- **Start with Windows** option in the menu. It starts the tray icon only.

## Set up

1. Install wireproxy. Wireproxy UI does not include it.
2. Create `wireproxy.conf`, with the path of your WireGuard file:

   ```
   WGConfig = C:\vpn\wg.conf

   [Socks5]
   BindAddress = 127.0.0.1:25344
   ```

3. Start Wireproxy UI. The settings window opens the first time. Check the
   command lines, then save. Empty the line of a browser that you do not use:
   this hides it from the menu.
4. Click the tray icon and choose **Start Vivaldi** or **Start Edge**.

## Settings

![Settings window](docs/settings.png)

The default command lines are:

```
"C:\vpn\wireproxy.exe" -c "C:\vpn\wireproxy.conf"
"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe" --proxy-server="socks5://127.0.0.1:25344" --user-data-dir="%LOCALAPPDATA%\Vivaldi-VPN" --webrtc-ip-handling-policy=disable_non_proxied_udp
"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --proxy-server="socks5://127.0.0.1:25344" --user-data-dir="%LOCALAPPDATA%\Edge-VPN"
```

- Put paths that contain spaces in double quotes.
- Relative paths are relative to the folder of the program being started.
- Do not use wireproxy's `-d` (daemon) option: the app could not stop it.
- `--proxy-server` must match `BindAddress` in `wireproxy.conf`.
- `--user-data-dir` gives the tunnel its own browser profile, so your normal
  browser can stay open outside the tunnel. Remove it to use your main profile.
  In that case, close the browser before you start it from the app: a browser
  that is already open ignores the proxy, and the app then warns you.
- If the browser has several profiles in this folder, choose one with
  `--profile-directory="Profile 1"`. `edge://version` or `vivaldi://about`
  shows the name of the folder.
- To tunnel only some sites, use `--proxy-pac-url` instead of `--proxy-server`.

Any other Chromium browser (Chrome, Brave...) works in place of Vivaldi. The
menu then still says "Vivaldi".

### WebRTC can reveal your real IP address

WebRTC, used for calls in web pages, sends data over UDP. This bypasses the
proxy, so any web page can find your real IP address.

- **Vivaldi**: `--webrtc-ip-handling-policy=disable_non_proxied_udp` prevents
  this. Calls may work less well. If your saved command line does not have this
  option, the app warns you: add it in the settings.
- **Edge** ignores this option, so **your real IP address is not hidden**. On a
  computer managed by a company, `edge://policy` may show a
  `WebRtcLocalhostIpHandling` policy that sets how Edge behaves.

Use Vivaldi when your address must stay hidden. You can check with
[ipleak.net](https://ipleak.net).

Settings and logs are in `%APPDATA%\WireproxyUI`.

## Good to know

- Stopping a browser closes its windows as if you had clicked their X. If it
  asks for a confirmation, answer it: the app never forces it to close.
  Vivaldi does ask by default: search for "exit confirmation" in its settings
  to turn this off.
- The tray icon's tooltip says when a browser is open without the tunnel.
  **Stop everything** and **Quit** leave such a browser open.
- **Quit** stops wireproxy and the browsers that use the tunnel. If one of them
  stays open, the app does not quit.
- "Running" means that the wireproxy program is running. It does not prove
  that the WireGuard server answers: see the log if pages do not load.

## Download

The [Releases](../../releases) page has two files. Neither needs Python.

- **WireproxyUI-Setup-x.y.z.exe**: installer. Installs for the current user
  without admin rights, and has an uninstaller. Your settings are kept when
  uninstalling.
- **WireproxyUI.exe**: portable version, just run it.

### Updates

The app checks for a new release at startup and then once a day.
**Check for updates...** in the menu checks at once and shows the running
version. When a new version is out, you can install it, see what's new, or
wait.

Installing downloads the installer, checks it against the `SHA256SUMS.txt`
file published with the release, installs it with your previous choices and
restarts Wireproxy UI. The browsers stay open meanwhile. wireproxy stops for a few
seconds and starts again if it was running. The portable version opens the
release page instead.

The check goes to github.com only, outside the tunnel. When offline it stays
silent.

## Run from source

Requirements: Windows 10 or 11, Python 3.9+.

```
pip install -r requirements.txt
pythonw wireproxy_ui.py
```

## Build and release

GitHub Actions builds the exe and the installer on every push to `main`, and
tests the exe with a stand-in for wireproxy and the real Vivaldi and Edge. To release,
publish a release on GitHub with a new tag such as `v1.0.0`, or push the tag.
The build attaches the files and the release notes are written from the commit
history.

To build the exe yourself:

```
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --noconsole --icon icons/wireproxy_ui.ico --name WireproxyUI --add-data "icons;icons" wireproxy_ui.py
```

`tools/make_icon.py` (needs Pillow) redraws the icons.

### Publish a release from a PC

```
python tools/new_release.py
```

The script asks which number to increase (patch, minor or major), then
publishes the release with [GitHub CLI](https://cli.github.com) (`gh`), signed
in with `gh auth login`. The release contains what is on GitHub, so push your
changes first. Add `--dry-run` to publish nothing.

## License

MIT, see [LICENSE](LICENSE).
