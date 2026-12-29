# Wireproxy UI

A Windows tray app that starts and stops
[wireproxy](https://github.com/windtf/wireproxy) and Vivaldi, to browse
through a WireGuard VPN without a network adapter or admin rights.

![icon](docs/icon_preview.png)

wireproxy connects to your WireGuard server and offers the connection as a
local SOCKS5 proxy. Vivaldi is started with a command line that uses this
proxy. The rest of the PC keeps its normal connection.

## Features

- **Tray icon**: green while wireproxy runs, grey otherwise. Click it for the
  menu.
- **Start and stop** wireproxy and Vivaldi, together or separately. Starting
  both waits until wireproxy accepts connections, then opens Vivaldi. If
  wireproxy fails, Vivaldi does not start.
- **Recognisable Vivaldi**: the Vivaldi that uses the tunnel has a small green
  tunnel on its taskbar icon, so you can tell it from your normal one.
- **Configurable command lines** for both programs.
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

3. Start Wireproxy UI. The settings window opens the first time. Check both
   command lines, then save.
4. Click the tray icon and choose **Start wireproxy and Vivaldi**.

## Settings

![Settings window](docs/settings.png)

The default command lines are:

```
"C:\vpn\wireproxy.exe" -c "C:\vpn\wireproxy.conf"
"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe" --proxy-server="socks5://127.0.0.1:25344" --user-data-dir="%LOCALAPPDATA%\Vivaldi-VPN"
```

- Put paths that contain spaces in double quotes.
- Relative paths are relative to the folder of the program being started.
- Do not use wireproxy's `-d` (daemon) option: the app could not stop it.
- `--proxy-server` must match `BindAddress` in `wireproxy.conf`.
- `--user-data-dir` gives the tunnel its own Vivaldi profile, so your normal
  Vivaldi can stay open outside the tunnel. Remove it to use your main profile.
  In that case, close Vivaldi before you start it from the app: a Vivaldi that
  is already open ignores the proxy, and the app then warns you.
- To tunnel only some sites, use `--proxy-pac-url` instead of `--proxy-server`.

Any Chromium browser (Chrome, Edge, Brave...) works in place of Vivaldi.

Settings and logs are in `%APPDATA%\WireproxyUI`.

## Good to know

- Stopping Vivaldi closes its windows as if you had clicked their X. If it
  asks for a confirmation, answer it: the app never forces it to close.
  Vivaldi does ask by default: search for "exit confirmation" in its settings
  to turn this off.
- The tray icon's tooltip says when Vivaldi is open without the tunnel. **Quit**
  leaves such a Vivaldi open.
- **Quit** stops wireproxy, and Vivaldi if it uses the tunnel. If Vivaldi stays open, the app does not quit.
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
restarts Wireproxy UI. Vivaldi stays open meanwhile. wireproxy stops for a few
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
tests the exe with a stand-in for wireproxy and the real Vivaldi. To release,
publish a release on GitHub with a new tag such as `v1.0.0`, or push the tag.
The build attaches the files and the release notes are written from the commit
history.

To build the exe yourself:

```
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --noconsole --icon icons/wireproxy_ui.ico --name WireproxyUI --add-data "icons;icons" wireproxy_ui.py
```

`tools/make_icon.py` (needs Pillow) redraws the icons.

## License

MIT, see [LICENSE](LICENSE).
