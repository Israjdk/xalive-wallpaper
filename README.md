# Xalive Wallpaper

A small, native Linux live-wallpaper app for X11 desktops such as XFCE.
It uses GTK 3 for the interface, [mpv](https://mpv.io/) for video wallpapers,
and WebKitGTK for interactive HTML/Web wallpapers. It does not require Flatpak.

> **Note:** this project was made with AI assistance (GitHub Copilot). It
> started as a personal experiment: I didn't want to use Hidamari or other
> existing programs, so I asked an AI to build one. It is provided as-is and may
> contain bugs. If you find one, feel free to fix it: the main application lives
> in [`xalive.py`](xalive.py), with web rendering in `core/` and additional
> wallpaper sources in `sources/`. Pull requests are welcome.

## Demo

Short clips recorded on the real desktop (no audio, some sped up).

**Opening Xalive**: The wallpaper keeps playing and the desktop icons stay in place while the Xalive window opens.

![Opening Xalive](docs/videos/abrir-xalive.gif)

**Library**: Browsing the library folder and applying a video as the wallpaper.

![Library](docs/videos/biblioteca.gif)

**Changing the wallpaper**: Picking another video from the library and switching to it.

![Changing the wallpaper](docs/videos/cambiar-wallpaper.gif)

**Download sources**: Switching between the MoeWalls, MotionBGs and Internet Archive sources and loading more results.

![Download sources](docs/videos/fuentes-de-descarga.gif)

**Downloading a wallpaper**: Downloading a wallpaper from the Download tab with its progress bar.

![Downloading a wallpaper](docs/videos/descargar.gif)

**Steam Workshop**: Sign in with Steam's QR code, browse native video wallpaper
cards, and subscribe; Steam downloads subscribed wallpapers through Wallpaper Engine.

**Settings**: Playback, desktop icons and their size, language, Steam library folders, per-monitor videos and pause exceptions (sped up).

![Settings](docs/videos/ajustes.gif)

The desktop icons shown are sample launchers, not real ones. The wallpapers are
third-party artwork used only to demonstrate the app; they are not included in
this repository.

## What's new in 1.3.0

### HTML and interactive wallpapers

- Wallpaper Engine **Web/HTML** items can run alongside native video wallpapers,
  including JavaScript, audio, and interactive controls.
- Switching workspaces hides and mutes a web wallpaper instead of destroying it.
  Returning restores the same page, media position, and interactive state when
  **Continue playback on desktop switch** is enabled.
- Background videos play their complete duration before looping, including WebM
  files affected by WebKitGTK/GStreamer's premature native-loop seeks.

### Release improvements

- WebKitGTK 4.1 and 4.0 are supported by the web renderer.
- Debian, Arch, AppImage, and per-user installs include all runtime modules.
- Release builds validate package contents and run the expanded regression suite.

See [CHANGELOG.md](CHANGELOG.md) for the complete release notes, including the
Steam Workshop and preview improvements introduced in 1.2.0.

## Performance

Measured over 40 seconds of playback, with the wallpaper visible, on a laptop
with an Intel Core 3 100U (8 threads), 7.6 GB of RAM, mpv 0.37.0 and VAAPI
hardware decoding. The screen was 1368x768.

| Video | Format | Size | CPU (one core = 100 %) | RAM |
|-------|--------|------|------------------------|-----|
| Arlecchino (moewalls) | H.264, 3840x2160, 60 fps | 78 MB | 13.8 % (mpv 11.3 % + app 2.4 %) | 283 MB |
| Train | H.264, 3840x2160, 60 fps | 65 MB | 14.1 % (mpv 11.6 % + app 2.5 %) | 278 MB |
| Train, FPS limit 30 | H.264, 3840x2160, 60 fps | 65 MB | 9.9 % (mpv 7.5 % + app 2.4 %) | 279 MB |
| Train, window maximized (paused) | H.264, 3840x2160, 60 fps | 65 MB | 2.0 % (mpv 0.0 % + app 2.0 %) | 265 MB |

Re-measured with version 1.1 (tray icon, favorites and virtual desktops included);
the app itself costs about 1 point more CPU than before.

That is about 1.7 % of the total CPU of the machine while playing 4K at 60 fps.
Without hardware decoding the load is much higher, so make sure your VAAPI
driver works (`vainfo`). When another application is maximized, playback pauses
and the CPU use drops to almost zero.

If you want it lighter still, **Settings → Playback → FPS limit** (60, 30, 24 or
15) drops frames before display. On a 4K 60 fps video, capping to 30 fps cut
mpv from about 11.6 % to 7.5 % CPU in the measurement above; it never raises a video's own
frame rate. Changing it restarts the running wallpaper so it takes effect at once.

## Favorites and volume

In the Library and Workshop sections every wallpaper has a star: click it to mark a
favorite, and use the **★ Favorites** button of each section to show only those. In Settings → Playback the
**Volume** slider changes the sound of the running wallpaper immediately (audio
still has to be enabled, and only the first monitor plays sound).

![Favorites](docs/videos/favoritos.gif)

## Smooth transition

When you change wallpaper, the new one fades in over the old one (needs a
compositor, such as xfwm4 with compositing on). It can be turned off in
Settings → Playback.

![One wallpaper per virtual desktop, with the fade](docs/videos/escritorios-virtuales.gif)

## One wallpaper per virtual desktop

Enable **Virtual desktops** in Settings: each workspace remembers the wallpaper
you applied on it and switches automatically when you change workspace.
With **Continue playback on desktop switch** enabled, native videos resume from
their saved position and web wallpapers keep the same page instance, media
position, and interactive state. While you are on another workspace, a hidden
web wallpaper is muted and its media is paused. Disable the option to start each
wallpaper from the beginning when you return.

The same section lists every virtual desktop of your session with a **Choose**
button: pick Library or Workshop, click a wallpaper, and you return to Settings
with it assigned to that desktop. **Forget assignments** clears them.

## Tray icon

With the `gir1.2-ayatanaappindicator3-0.1` package installed, Xalive adds a
status-area icon with: Open Xalive, Pause/Resume, Stop wallpaper and Quit. Without that package the icon is
simply not shown. Manual pause stays on until you resume it, even if you
close a maximized window.

## Compatibility

Xalive is plain Python (GTK 3 + mpv) running on X11, so it should work on
practically any Linux distribution: you only need to install the dependencies
with your distribution's package manager (see [Requirements](#requirements)).

Tested on **CachyOS** and **Linux Mint XFCE (X11)**, with CachyOS-specific
compatibility issues fixed. Xalive should work well on Mint XFCE. Other X11
desktops have not been tested, and window stacking differs between window
managers, so the result may vary there. Wayland is not supported.

## How it works

1. **Video.** For each monitor (or one area when monitors are mirrored) Xalive
   creates a borderless GTK window and embeds an `mpv` process in it. mpv
   decodes the video with hardware acceleration when available. Each area is
   controlled through mpv's IPC socket (pause/resume).
2. **Stacking.** The windows are placed right above the desktop window of
   `xfdesktop` (found with `wmctrl`) and below every other window, so the video
   behaves like a wallpaper. Both layers are `DOCK`-type, non-resizable windows,
   so they cover the whole screen even with the panel at the top, stay out of
   Discord's window picker and ignore Alt+drag / Alt+click. If something raises
   them out of order, Xalive rebuilds the layers automatically.
3. **Icons.** `xfdesktop` would paint over the video, so Xalive switches its
   icon style off through `xfconf-query` and draws its own transparent layer
   with the contents of your Desktop folder (names, icons, double click to
   open). Icons snap to a grid based on their size and their positions are
   saved. The original style is restored when the wallpaper stops. This layer
   can be turned off in the settings. A detailed explanation of the technique
   is in [docs/desktop-icons.md](docs/desktop-icons.md).
4. **Pausing.** Every 50 ms it reads (in-process, through libX11) the state of the topmost windows
   (`_NET_CLIENT_LIST_STACKING`). If one is maximized or fullscreen on the
   current workspace, mpv is paused and the CPU use drops to almost zero.
5. **Screens.** xrandr is used to list outputs and change resolutions (with a
   10 second confirmation and automatic revert). When the layout changes, the
   wallpaper rebuilds itself. Each monitor can have its own video.
6. **Resilience.** If `xfdesktop` crashes, Xalive starts it again and rebuilds
   the icon layer.
7. **Interface.** The GTK window (library, download browser with WebKitGTK,
   settings) saves everything in `~/.config/xalive/settings.json`.

## Comparison with other projects

| | Xalive Wallpaper | [Hidamari](https://github.com/jeffshee/hidamari) | [Komorebi](https://github.com/cheesecakeufo/komorebi) |
|---|---|---|---|
| Packaging | `.deb`, Arch package, AppImage or a plain script, no Flatpak | Flatpak (Flathub), unofficial AUR | `.deb` installer |
| Display server | X11 only | X11 and GNOME Wayland | X11 |
| Desktops tested | XFCE (Linux Mint) | several, GNOME focused | several |
| Video backend | mpv | VLC or mpv | GStreamer |
| Web page wallpapers | yes: HTML, JavaScript, audio and interaction | yes | no |
| Own desktop icons | yes, resizable, grid snapping (XFCE) | no | desktop widgets |
| Per-monitor videos and resolution | yes | multi-monitor support | limited |
| Pause when a window is maximized | yes | yes (X11) | no |
| Built-in wallpaper downloader | yes: MoeWalls, MotionBGs and Internet Archive | no (plays URLs and streams) | no |
| Wallpaper Engine Workshop (video) | yes: reads your subscriptions, searches and downloads; finds Steam libraries on other disks | no | no |
| Recovers from desktop crashes | yes: restarts `xfdesktop` and rebuilds its layers | not documented | not documented |
| Maintenance | hobby project, AI-assisted | actively maintained | no commits since 2018 |

The table is a summary based on each project's public description and may be
out of date; check their pages for current details.

Xalive is a **hobby project, built with AI assistance and open source**. It
exists because I wanted something native, without Flatpak, working on X11 with
XFCE icons. It is open precisely so it can improve: if something needs fixing I
will do it myself or with help, and contributions are welcome. If you need
Wayland or a more mature project, use Hidamari or the others.

## Installation

Download the package for your distribution from the
[Releases](https://github.com/Israjdk/xalive-wallpaper/releases) page:

```sh
sudo apt install ./xalive_1.3.0_all.deb                       # Debian, Ubuntu, Linux Mint
sudo pacman -U xalive-1.3.0-1-any.pkg.tar.zst                 # Arch
chmod +x xalive-1.3.0-x86_64.AppImage && ./xalive-1.3.0-x86_64.AppImage
```

The `.deb` and Arch packages install their dependencies automatically. The
AppImage bundles the application runtime, including GTK, WebKitGTK, Python and
mpv; it still needs an X11 desktop session, compatible host graphics drivers,
and Steam separately for Workshop downloads. Or run `./install.sh` from a clone
(per user, no root). The `.deb` and Arch packages are built with
`packaging/build.sh <version>`; `packaging/build-appimage.sh <version>` builds
the AppImage when `appimage-builder` is installed.

## Requirements

On Linux Mint, install the system packages:

```sh
sudo apt install mpv python3-gi gir1.2-gtk-3.0 wmctrl
```

On other distributions install the equivalent packages (mpv, PyGObject, GTK 3
introspection data, wmctrl, xrandr and xfconf), for example:

```sh
sudo dnf install mpv python3-gobject gtk3 wmctrl xrandr xfconf   # Fedora
sudo pacman -S mpv python-gobject gtk3 wmctrl xorg-xrandr xfconf # Arch
```

The package names above come from each distribution's repositories but have
not been tested here.

Install it for your user (no root, no terminal needed afterwards):

```sh
./install.sh            # adds "Xalive Wallpaper" to the applications menu
./install.sh --remove   # uninstalls (settings are kept)
```

In **Settings**, turn on **Initial session** to start it with XFCE
(an XDG autostart entry, no extra tools) and **Recordar el último fondo al
abrir** to re-apply the last wallpaper, fit and audio choice automatically.
When started by the session it stays hidden and waits for xfdesktop and the
compositor if they are not ready yet. Closing the window while a wallpaper is
active keeps it running in the background; open the program again to bring the
window back. Use **Detener fondo** and then close the window to quit.

Playback uses mpv hardware decoding (`--hwdec=auto-safe`, VA-API on Intel/AMD)
with its `fast` profile; it falls back to software decoding if no GPU decoder
is available (much higher CPU on 4K videos). Window state is only polled once
per second while "Pausar con ventanas maximizadas" is on.

Or run the graphical interface directly from an X11 session:

```sh
python3 xalive.py
```

Choose a video, select how it fits the screen, and optionally enable audio.
Click **Apply wallpaper** to start playback or **Stop wallpaper** to restore
the desktop. Closing the control window also stops playback. The icon-size
slider ranges from 24 to 128 pixels and updates the desktop icons immediately.
The "Mostrar iconos del escritorio" switch turns the icon layer off if you
prefer a clean wallpaper; it takes effect immediately.
The **Download** tab has two views:

- **Explore** is a native gallery (thumbnail, title, resolution) for MoeWalls,
  MotionBGs and Internet Archive, with search and "load more". **Download**
  saves the original file unmodified into the library folder, with progress and
  a cancel button, and it then appears in the Library. MotionBGs and Internet
  Archive are fetched directly; MoeWalls only reveals its file link through its
  own download button, so a hidden, ad-blocked browser view presses it for you.
- **Browser** embeds WebKitGTK (loaded on demand; install
  `gir1.2-webkit2-4.1` or `gir1.2-webkit2-4.0`) with shortcuts to MoeWalls,
  MyLiveWallpapers, MotionBGs, Pixabay and Internet Archive, for anything the
  gallery does not cover.

Both use the same protection: a built-in list of ad and pop-under networks is
blocked, pop-ups are refused, and pages that try to redirect you to another site
without you clicking are stopped. The catalog code lives in `xalive_sources.py`
(keep it next to `xalive.py`); sites may change their HTML, which would
require updating it. MyLiveWallpapers sits behind an anti-bot check, so it is
browser-only. Respect each site's terms and the wallpapers' licenses.
The **Library** section lets you pick a folder of videos and shows a thumbnail of
each one (cached in `~/.cache/xalive/thumbs`). Search by filename, select a card,
then use the previous/next controls in the left panel to switch and apply
wallpapers from the current Library or Workshop collection. The panel also
shows a small animated preview of the selected wallpaper; navigation remains
below it in the sidebar. Workshop search uses compact cards in a scrollable,
multi-column grid.
The main window uses the desktop's maximize/restore controls and has a
fullscreen button; **F11** toggles fullscreen and **Escape** leaves fullscreen.
Workshop navigation preserves the maximized or fullscreen state.
The **Pause with maximized or fullscreen windows** switch (on by default)
pauses the video, using mpv's IPC, while a maximized or fullscreen window is
visible on the current workspace; floating windows leave it playing.
Applications listed under **Exceptions** (by
window class, e.g. `vlc`) never pause it, which suits apps that
use transparency.
Drag icons to snap them to a compact grid based on the selected icon size.
Names are always shown in full, wrapping onto as many lines as needed; rows
are sized to fit the longest name and occupied cells are skipped. Their size and positions are saved in
`~/.config/xalive/settings.json` (or `$XDG_CONFIG_HOME` when set; settings from the
old `livewallpaper` folder are copied on first run).

The wallpaper adapts on its own to each monitor: if the screen resolution
changes or a monitor is plugged in or removed, the video and icon layer are
rebuilt to match. Mirrored monitors share a single player. The **Monitores**
section of the Settings tab lists active monitors with their available
resolutions (`xrandr` modes) and a video picker, so each monitor can play its
own wallpaper (monitors without one use the main video; mirrored monitors
share one player, and only the first player has sound). Choosing a resolution applies it with a
10-second confirmation that reverts automatically, and is restored on the next start.
"Automática" leaves the resolution to the system. Inactive outputs are never
enabled automatically or used to create wallpaper windows. A lower resolution also
reduces GPU load.

The command-line mode is still available by passing a video path:

```sh
python3 xalive.py "/path/to/video.mp4"
```

That mode runs in the foreground. Press `Ctrl+C` in its terminal to stop it.
Playback is muted by default; `--audio` enables audio. Videos fill each
monitor and are cropped by default; pass `--fit contain` to preserve the whole
frame (letterboxing may appear).

When `xfdesktop` is running, the program temporarily hides its native desktop
icons and draws a lightweight replacement layer above the video. It shows
files, folders, and launchers from the XDG Desktop folder, supports opening
them with a double-click, and restores the previous XFCE icon setting when the
program exits. Launchers use their configured icon and display name rather
than the `.desktop` filename. Names are shown in full, wrapped across lines.
Icons are arranged in a grid sized to the selected icon and snap to free cells when dragged. Their positions are saved between runs.
The
transparent icon layer is stacked above the video and below normal application
windows. The video itself is an X11 desktop-type window, stacked above XFCE's
static background and below regular application windows; it does not behave as
a dock or change the display layout.
Stop it normally with `Ctrl+C` or a session signal so the original XFCE icon
setting is restored; a forced kill (`SIGKILL`) cannot run cleanup.

For XFCE autostart, open **Session and Startup → Application Autostart** and
add a command such as:

```sh
python3 "/path/to/xalive.py" "/path/to/video.mp4"
```

To stop an autostarted instance, end its `xalive.py` process from XFCE's
session controls or a terminal.

## HTML and interactive web wallpapers

Installed Wallpaper Engine items whose project type is **Web** can be applied
from **Workshop → Subscribed**. Xalive renders the HTML entry point with
WebKitGTK, so JavaScript animations, audio, buttons, and other page interactions
keep working. The appropriate GStreamer codecs must be installed for the media
used by each wallpaper.

Web wallpapers participate in workspace switching without being reloaded. While
hidden on another workspace, the page is muted and WebKit pauses its media;
returning shows the same page again. Video loops play the file's complete
duration and restart directly, without an artificial canvas or crossfade.
Wallpaper Engine **Scene** and application wallpapers still require the original
engine and are not supported.

## Wallpaper Engine Workshop (video and web)

If you own Wallpaper Engine on Steam, supported video and web wallpapers you
subscribed to in its Workshop show up in their own **Workshop** tab (separate
from your Library folder and the downloader). Press Refresh there after
subscribing to more. Xalive reads
`steamapps/workshop/content/431960/*/project.json` from your Steam libraries
(native and Flatpak Steam, plus any extra library on another disk). Scene and
application wallpapers are not supported.

**Custom Steam folders.** If Steam lives on another disk, Xalive reads the
libraries listed in Steam's `libraryfolders.vdf`, and in Settings → Steam you
can also add or remove folders by hand (a Steam library, its `steamapps` folder
or the `workshop/content/431960` folder itself).

The **Explore** sub-tab shows no wallpapers until you sign in with Steam's QR
code. The login dialog offers QR sign-in only; Xalive never asks for or reads
your password. After login, Xalive displays native Workshop cards instead of
embedding Steam's full browsing website. Steam's web session cookies are kept
in a private SQLite store under `~/.local/share/xalive/steam-web`; the
temporary session identifier is saved there with private file permissions and
restored automatically while the session remains valid, so you do not need to
scan the QR code every time. Use
**Subscribe** on a card to subscribe through Steam. After a successful
subscription, Xalive asks Steam to launch Wallpaper Engine to process it; Steam
controls when the download starts. Xalive watches the
Steam Workshop folder and adds newly downloaded supported wallpapers to
**Subscribed** automatically. Video cards show a short looping preview generated
from each installed video. If Wallpaper Engine is not installed, use the install
button in the Workshop panel first. WebKitGTK is required for the QR login
dialog (see the WebKitGTK package above).

The Workshop Explore page uses a compact multi-column gallery with a details
panel for the selected item, including its description, tags, and available
subscription statistics. Grid cards play Steam-provided animated previews when available, and the
selected item's details panel shows its preview as well. Static covers remain
static, and unavailable previews are identified rather than left as unexplained
black cards. Animations pause when their widgets are not visible. In Settings → Cache, you can
disable thumbnail caching, check its size, or clear it. This cache stores cover
images and generated thumbnails, not full wallpaper videos.
The **Workshop** entry in the left navigation opens a compact dropdown below it
for **Subscribed** and **Explore**, keeping those controls out of the page header.
Explore uses compact square cards with centered 4:3 previews.

Items in Steam libraries can be removed with **Delete** in the **Subscribed**
sub-tab. If you remain subscribed, Steam may download an item again; wallpapers
currently in use cannot be deleted. Older SteamCMD password/session files from
previous Xalive versions are no longer used and are left untouched.
These files belong to their
authors, so use them only on your own computer.

## Language

The interface is available in Spanish and English (`xalive_i18n.py`). By
default it follows your system locale (`es*` → Spanish, otherwise English); you
can pick one in Settings → Language. The change applies after restarting the app.

## Current scope

- X11 only; Wayland is not supported yet.
- Starts one mpv process per detected monitor for native videos; HTML wallpapers
  use WebKitGTK and are currently applied per monitor area.
- The replacement icon layer covers the X11 screen; icon positions snap to a
  size-dependent grid.
- Window-minimize icons and removable-device icons are not included. Right-clicking
  the desktop offers a reduced menu: create folder/document, open terminal,
  display settings, desktop settings, refresh.
- The graphical interface provides wallpaper selection, fit mode, audio, icon
  size, a selected-item preview, and start/stop controls; it does not include a
  playback playlist.
- Transparent icons require the XFCE compositor to be enabled.

## License

[MIT](LICENSE): you can use, modify and share the code freely.
