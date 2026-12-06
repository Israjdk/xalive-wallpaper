# Xalive Wallpaper

A small, native Linux live-wallpaper app for X11 desktops such as XFCE.
It uses GTK 3 for the interface, [mpv](https://mpv.io/) for video wallpapers,
and WebKitGTK for interactive HTML/Web wallpapers. It does not require Flatpak.

The interface is a dark, sidebar-based window with five sections: **Library**,
**Workshop**, **Settings**, **Download** and a **Browser**. Everything is
translated into Spanish and English.

> **Note:** this project was made with AI assistance (GitHub Copilot). It
> started as a personal experiment: I didn't want to use Hidamari or other
> existing programs, so I asked an AI to build one. It is provided as-is and may
> contain bugs. If you find one, feel free to fix it: the application uses a
> modular interface (`ui/`), runtime logic (`core/`), wallpaper sources
> (`sources/`) and system integration (`system/`), with `xalive_new.py` as the
> entry point. The monolithic `xalive.py` remains as a fallback. Pull requests
> are welcome.

## Interface

The new dark interface, with sidebar navigation and a wallpaper preview panel.

| Library | Workshop |
|---------|----------|
| ![Library](docs/screenshots/library.png) | ![Workshop](docs/screenshots/workshop.png) |

| Settings | Download |
|----------|----------|
| ![Settings](docs/screenshots/settings.png) | ![Download](docs/screenshots/download.png) |

## In action

Short clips recorded on the real desktop (no audio, some sped up). The
wallpapers are third-party artwork used only to demonstrate the app; they are
not included in this repository.

**Opening Xalive** — the wallpaper keeps playing and the desktop icons stay in place:

![Opening Xalive](docs/videos/abrir-xalive.gif)

**Changing the wallpaper** — picking another video and switching to it:

![Changing the wallpaper](docs/videos/cambiar-wallpaper.gif)

**One wallpaper per virtual desktop** — each workspace remembers its wallpaper and crossfades on switch:

![Virtual desktops](docs/videos/escritorios-virtuales.gif)

**Download sources** — MoeWalls, MotionBGs and Internet Archive:

![Download sources](docs/videos/fuentes-de-descarga.gif)

**Steam Workshop** — sign in with Steam's QR code and subscribe to Wallpaper
Engine wallpapers:

![Workshop](docs/videos/workshop-suscribir-en-steam.gif)

## What's new in 1.3.0

### HTML and interactive wallpapers

- Wallpaper Engine **Web/HTML** items can run alongside native video wallpapers,
  including JavaScript, audio, and interactive controls.
- Switching workspaces hides and mutes a web wallpaper instead of destroying it.
  Returning restores the same page, media position, and interactive state when
  **Continue playback on desktop switch** is enabled.
- Background videos play their complete duration before looping, including WebM
  files affected by WebKitGTK/GStreamer's premature native-loop seeks.

### New dark interface

- A redesigned, dark, sidebar-based window with a selected-wallpaper preview
  panel and previous/next controls. The code is organized into a modular `ui/`
  package (library, workshop, browser and settings tabs).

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

That is about 1.7 % of the total CPU of the machine while playing 4K at 60 fps.
Without hardware decoding the load is much higher, so make sure your VAAPI
driver works (`vainfo`). When another application is maximized, playback pauses
and the CPU use drops to almost zero.

If you want it lighter still, **Settings → Playback → FPS limit** (60, 30, 24 or
15) drops frames before display. On a 4K 60 fps video, capping to 30 fps cut
mpv from about 11.6 % to 7.5 % CPU in the measurement above; it never raises a
video's own frame rate. Changing it restarts the running wallpaper so it takes
effect at once.

## Features

- **Video wallpapers** with mpv (hardware decoding, FPS limit, per-monitor videos).
- **Web/HTML wallpapers** via WebKitGTK: JavaScript, audio and interaction.
- **Steam Workshop** support: QR sign-in, native cards, subscribe, animated previews.
- **Built-in downloader** for MoeWalls, MotionBGs and Internet Archive.
- **Desktop icons** layer with grid snapping, resizing and saved positions.
- **Favorites**, **volume**, **crossfade** transitions and **per-desktop** wallpapers.
- **Tray icon** (optional), **pause with maximized windows**, monitor handling.
- **Spanish and English** interface.

## Installation

Download the package for your distribution from the
[Releases](https://github.com/Israjdk/xalive-wallpaper/releases) page:

```sh
sudo apt install ./xalive_1.3.0_all.deb                       # Debian, Ubuntu, Linux Mint
sudo pacman -U xalive-1.3.0-1-any.pkg.tar.zst                 # Arch
chmod +x xalive-1.3.0-x86_64.AppImage && ./xalive-1.3.0-x86_64.AppImage
```

The `.deb` and Arch packages install their dependencies automatically. The
AppImage bundles the application runtime (GTK, WebKitGTK, Python and mpv); it
still needs an X11 desktop session, compatible host graphics drivers, and Steam
separately for Workshop downloads. Or run `./install.sh` from a clone
(per user, no root).

## Requirements

On Linux Mint:

```sh
sudo apt install mpv python3-gi gir1.2-gtk-3.0 wmctrl
```

On other distributions install the equivalent packages (mpv, PyGObject, GTK 3
introspection data, wmctrl, xrandr and xfconf), for example:

```sh
sudo dnf install mpv python3-gobject gtk3 wmctrl xrandr xfconf   # Fedora
sudo pacman -S mpv python-gobject gtk3 wmctrl xorg-xrandr xfconf # Arch
```

Install it for your user (no root, no terminal needed afterwards):

```sh
./install.sh            # adds "Xalive Wallpaper" to the applications menu
./install.sh --remove   # uninstalls (settings are kept)
```

Or run the graphical interface directly from an X11 session:

```sh
python3 xalive.py
```

The command-line mode is still available by passing a video path:

```sh
python3 xalive.py "/path/to/video.mp4"
```

## Usage

- **Library** — pick a folder of videos, browse thumbnails, search, favorite,
  and apply a wallpaper. A small animated preview shows the selected item.
- **Workshop** — browse your Wallpaper Engine subscriptions or the online
  Workshop (requires Steam QR sign-in). Subscribe, refresh and delete items.
- **Settings** — playback (volume, FPS, crossfade), desktop icons, virtual
  desktops, monitors, pause exceptions, language and cache.
- **Download** — browse and download wallpapers from MoeWalls, MotionBGs and
  Internet Archive, or use the embedded WebKitGTK browser for other sites.

Web wallpapers participate in workspace switching without being reloaded. While
hidden on another workspace, the page is muted and WebKit pauses its media;
returning shows the same page again.

## How it works

1. **Video.** For each monitor (or one area when mirrored) Xalive creates a
   borderless GTK window and embeds an `mpv` process in it, controlled through
   mpv's IPC socket.
2. **Stacking.** Windows are placed right above `xfdesktop` and below normal
   windows, so the video behaves like a wallpaper. Layers rebuild automatically
   if anything raises them out of order.
3. **Icons.** Xalive switches off XFCE's icon style and draws its own
   transparent layer with the contents of your Desktop folder (names, icons,
   double-click to open, grid snapping). See
   [docs/desktop-icons.md](docs/desktop-icons.md).
4. **Pausing.** Window state is polled in-process; a maximized or fullscreen
   window pauses playback, dropping CPU use to almost zero.
5. **Screens.** `xrandr` lists outputs and changes resolutions (with a 10-second
   confirmation). The wallpaper rebuilds itself when the layout changes.
6. **Resilience.** If `xfdesktop` crashes, Xalive restarts it and rebuilds the
   icon layer.

## Comparison with other projects

| | Xalive Wallpaper | [Hidamari](https://github.com/jeffshee/hidamari) | [Komorebi](https://github.com/cheesecakeufo/komorebi) |
|---|---|---|---|
| Packaging | `.deb`, Arch package, AppImage or a plain script, no Flatpak | Flatpak (Flathub), unofficial AUR | `.deb` installer |
| Display server | X11 only | X11 and GNOME Wayland | X11 |
| Video backend | mpv | VLC or mpv | GStreamer |
| Web page wallpapers | yes: HTML, JavaScript, audio and interaction | yes | no |
| Own desktop icons | yes, resizable, grid snapping (XFCE) | no | desktop widgets |
| Per-monitor videos and resolution | yes | multi-monitor support | limited |
| Pause when a window is maximized | yes | yes (X11) | no |
| Built-in wallpaper downloader | yes: MoeWalls, MotionBGs and Internet Archive | no | no |
| Wallpaper Engine Workshop | yes | no | no |
| Maintenance | hobby project, AI-assisted | actively maintained | no commits since 2018 |

The table is a summary based on each project's public description and may be
out of date; check their pages for current details.

## Current scope

- X11 only; Wayland is not supported yet.
- One mpv process per monitor for native videos; HTML wallpapers use WebKitGTK.
- Transparent icons require the XFCE compositor to be enabled.

## License

[MIT](LICENSE): you can use, modify and share the code freely.
