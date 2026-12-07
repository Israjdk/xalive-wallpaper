# Xalive Wallpaper

A native Linux live-wallpaper application for X11 desktops (XFCE, MATE, etc.). It uses **GTK 3** for the interface, **[mpv](https://mpv.io/)** for video wallpapers, and **WebKitGTK** for interactive HTML/Web wallpapers. No Flatpak required.

The interface is a dark, sidebar-based window with five sections: **Library**, **Workshop**, **Settings**, **Download**, and a **Browser**. Everything is translated into Spanish and English.

> **Note:** This project was made with AI assistance (GitHub Copilot). It started as a personal experiment—I didn't want to use Hidamari or other existing programs, so I asked an AI to build one. It is provided as-is and may contain bugs. If you find one, feel free to fix it: the application uses a modular interface (`ui/`), runtime logic (`core/`), wallpaper sources (`sources/`) and system integration (`system/`), with `xalive_new.py` as the entry point. The monolithic `xalive.py` remains as a fallback. Pull requests are welcome.

---

## 🎬 Showcase

### New Interface
![New Interface](docs/media/new-interfaz.png)
*Dark sidebar-based window with wallpaper preview panel and previous/next controls.*

### Interface Configuration
![Interface Configuration](docs/media/new-interfaz-config.png)
*Settings panel showing playback options, desktop icons, virtual desktops, monitors, and cache management.*

### Escenes Wallpaper (Video Scenes)
![Escenes Wallpaper](docs/media/escenes-wallpaper.mp4)
*Video wallpaper scenes rendered via mpv with hardware decoding and crossfade transitions.*

### Web Desktop (HTML/JS Wallpapers)
![Web Desktop](docs/media/escritorio-web.mp4)
*Interactive HTML/JavaScript wallpapers running via WebKitGTK with full JavaScript, audio, and interaction support.*

### Filters & Effects
![Filters](docs/media/filtros.mp4)
*Visual filters and effects applied to wallpapers.*

### Smooth Transitions
![Smooth Transition](docs/media/smooth-transition.mp4)
*Crossfade transitions between wallpapers and virtual desktop switching.*

### Workshop Subscription
![Workshop Subscription](docs/media/suscribirse.mp4)
*Steam Workshop integration with QR code sign-in, subscribe, and animated previews.*

### Video Preview
![Video Preview](docs/media/vista-previa.mp4)
*Animated thumbnail previews in the library and workshop tabs.*

---

## 🆕 What's New in 1.3.0

### Linux Wallpaper Engine as Renderer for Wallpaper Scenes
Xalive now integrates with **linux-wallpaper-engine** as an alternative renderer for Wallpaper Engine scenes. This allows you to use the upstream Wallpaper Engine Linux runtime directly for maximum compatibility with complex scenes (shaders, particles, audio-reactive effects, etc.).

- **Dual renderer mode**: Choose between Xalive's native WebKitGTK renderer or linux-wallpaper-engine for Workshop items
- **Scene fidelity**: linux-wallpaper-engine handles advanced Wallpaper Engine features that WebKitGTK cannot (custom shaders, compute shaders, advanced particle systems)
- **Seamless switching**: Toggle renderers per-wallpaper from the Workshop tab
- **Shared subscriptions**: Both renderers use the same Steam Workshop subscription cache

> **Note:** linux-wallpaper-engine must be installed separately (`pip install linux-wallpaper-engine` or via your distribution's package manager). Xalive detects it automatically.

### How Web Wallpapers Work (WebKitGTK Renderer)
Xalive's built-in **WebKitGTK renderer** runs HTML/CSS/JavaScript wallpapers natively on X11:

1. **Offscreen rendering**: WebKitGTK renders the page to an X11 window using a transparent RGBA visual
2. **Full JavaScript support**: ES6+, WebGL, Web Audio API, Canvas, Web Workers
3. **Video loop fix**: Custom userscript detects fullscreen `<video loop>` elements and restarts them on the real `ended` event (fixes WebKitGTK/GStreamer premature seeks on WebM)
4. **Workspace persistence**: Switching virtual desktops **hides and mutes** the webview instead of destroying it. Returning restores the exact same page, media position, JavaScript state, and interaction when "Continue playback on desktop switch" is enabled
5. **Ad blocking**: Built-in uBlock-origin-compatible filter lists (optional)
6. **Transparent background**: CSS-injected transparency so the page composites over the video layer or desktop
7. **Input handling**: Right-click opens Xalive's desktop menu; clicks notify the app to restore icon stacking
8. **Performance**: ~60 FPS target, configurable FPS limit (15/24/30/60), zoom control (0.1x–5x)

**Supported WebKitGTK versions:** 4.1 and 4.0 (Ubuntu 22.04 compatible)

### Desktop Icons — May Be Buggy
The custom desktop icon layer replaces XFCE's native icons with a transparent GTK window that draws icons over the wallpaper.

**Known issues:**
- Icons may not refresh immediately after file operations (fixed by 250ms debounced monitor)
- Grid snapping can misalign on multi-monitor setups with different DPI
- Context menu sometimes fails to close on second click
- Drag-and-drop between monitors not supported
- Special icons (Home, Trash, File System, removable devices) are not shown
- Window-minimize icons are not implemented

If icons become unresponsive, restart Xalive or toggle the icon layer in Settings → Desktop Icons.

### New Dark Interface
- Redesigned dark sidebar-based window with selected-wallpaper preview panel
- Modular `ui/` package (library, workshop, browser, settings tabs)
- Previous/next wallpaper controls in preview panel

### Release Improvements
- WebKitGTK 4.1 and 4.0 support
- Debian, Arch, AppImage, and per-user installs include all runtime modules
- Release builds validate package contents and run expanded regression suite

See [CHANGELOG.md](CHANGELOG.md) for complete release notes (including Steam Workshop and preview improvements from 1.2.0).

---

## ⚡ Performance

Measured over 40 seconds of playback with wallpaper visible, on a laptop with Intel Core 3 100U (8 threads), 7.6 GB RAM, mpv 0.37.0, VAAPI hardware decoding, 1368×768 screen.

| Video | Format | Size | CPU (one core = 100%) | RAM |
|-------|--------|------|------------------------|-----|
| Arlecchino (moewalls) | H.264, 3840×2160, 60 fps | 78 MB | 13.8% (mpv 11.3% + app 2.4%) | 283 MB |
| Train | H.264, 3840×2160, 60 fps | 65 MB | 14.1% (mpv 11.6% + app 2.5%) | 278 MB |
| Train, FPS limit 30 | H.264, 3840×2160, 60 fps | 65 MB | 9.9% (mpv 7.5% + app 2.4%) | 279 MB |
| Train, window maximized (paused) | H.264, 3840×2160, 60 fps | 65 MB | 2.0% (mpv 0.0% + app 2.0%) | 265 MB |

~1.7% of total CPU while playing 4K at 60 fps. Without hardware decoding the load is much higher—ensure your VAAPI driver works (`vainfo`). When another application is maximized, playback pauses and CPU drops to almost zero.

**Settings → Playback → FPS limit** (60, 30, 24, 15) drops frames before display. On 4K 60 fps, capping to 30 fps cut mpv from ~11.6% to ~7.5% CPU. Changing it restarts the running wallpaper immediately.

---

## ✨ Features

- **Video wallpapers** with mpv (hardware decoding, FPS limit, per-monitor videos)
- **Web/HTML wallpapers** via WebKitGTK: JavaScript, WebGL, audio, interaction
- **linux-wallpaper-engine renderer** for maximum Wallpaper Engine scene compatibility
- **Steam Workshop** support: QR sign-in, native cards, subscribe, animated previews
- **Built-in downloader** for MoeWalls, MotionBGs, Internet Archive
- **Desktop icons** layer with grid snapping, resizing, saved positions (may be buggy)
- **Favorites**, **volume**, **crossfade** transitions, **per-desktop** wallpapers
- **Tray icon** (optional), **pause with maximized windows**, monitor handling
- **Spanish and English** interface

---

## 📦 Installation

Download from the [Releases](https://github.com/Israjdk/xalive-wallpaper/releases) page:

```sh
sudo apt install ./xalive_1.3.0_all.deb                       # Debian, Ubuntu, Linux Mint
sudo pacman -U xalive-1.3.0-1-any.pkg.tar.zst                 # Arch
chmod +x xalive-1.3.0-x86_64.AppImage && ./xalive-1.3.0-x86_64.AppImage
```

The `.deb` and Arch packages install dependencies automatically. The AppImage bundles the runtime (GTK, WebKitGTK, Python, mpv); still needs X11 session, compatible graphics drivers, and Steam separately for Workshop downloads. Or run `./install.sh` from a clone (per user, no root).

### Requirements

**Linux Mint / Ubuntu / Debian:**
```sh
sudo apt install mpv python3-gi gir1.2-gtk-3.0 wmctrl
```

**Fedora:**
```sh
sudo dnf install mpv python3-gobject gtk3 wmctrl xrandr xfconf
```

**Arch:**
```sh
sudo pacman -S mpv python-gobject gtk3 wmctrl xorg-xrandr xfconf
```

**Optional (for linux-wallpaper-engine renderer):**
```sh
pip install linux-wallpaper-engine
# or
sudo pacman -S linux-wallpaper-engine   # Arch
```

### Per-user install (no root, no terminal afterwards)

```sh
./install.sh            # adds "Xalive Wallpaper" to applications menu
./install.sh --remove   # uninstalls (settings kept)
```

### Run directly from X11 session

```sh
python3 xalive_new.py
```

### Command-line mode (legacy)

```sh
python3 xalive_new.py "/path/to/video.mp4"
```

---

## 🖱️ Usage

- **Library** — Pick a folder of videos, browse thumbnails, search, favorite, apply. Animated preview shows selected item.
- **Workshop** — Browse Wallpaper Engine subscriptions or online Workshop (requires Steam QR sign-in). Subscribe, refresh, delete. **Choose renderer**: Xalive native (WebKitGTK) or linux-wallpaper-engine per item.
- **Settings** — Playback (volume, FPS, crossfade), desktop icons (with buggy notice), virtual desktops, monitors, pause exceptions, language, cache.
- **Download** — Browse/download from MoeWalls, MotionBGs, Internet Archive, or use embedded WebKitGTK browser for other sites.
- **Browser** — Full WebKitGTK browser tab for previewing web wallpapers before applying.

Web wallpapers participate in workspace switching without reload: hidden workspaces mute the page and pause media; returning restores the exact same state.

---

## ⚙️ How It Works

### 1. Video Layer (mpv)
For each monitor (or one area when mirrored), Xalive creates a borderless GTK window and embeds an `mpv` process via `--wid`, controlled through mpv's IPC socket.

### 2. Web Layer (WebKitGTK or linux-wallpaper-engine)
- **Native renderer**: Creates a transparent X11 window (`GDK_WINDOW_TYPE_HINT_DOCK`, `keep_below`), hosts a `WebKit2.WebView` with offscreen rendering, custom userscripts for video looping, ad blocking, and workspace persistence.
- **linux-wallpaper-engine renderer**: Delegates to the upstream `linux-wallpaper-engine` Python package which runs the Wallpaper Engine runtime (Chromium-based) and composites output to an X11 window.

### 3. Stacking Order (bottom → top)
```
xfdesktop window          (plain background, no icons)
Xalive video window(s)    (one per monitor, mpv embedded)
Xalive web window(s)      (one per monitor, WebKitGTK or linux-wallpaper-engine)
Xalive icon layer         (transparent, full-screen, sticky, skip-taskbar, skip-pager)
normal application windows
panel
```

### 4. Desktop Icons (XFCE)
Xalive disables XFCE's native icon style (`xfce4-desktop:/desktop-icons/style = 0`) and draws its own transparent layer reading `~/Desktop` (or XDG Desktop dir). Icons are `Gtk.EventBox` widgets in a `Gtk.Fixed` grid, positions saved to `~/.config/xalive/settings.json`. Double-click launches, drag snaps to grid, right-click shows context menu. `Gio.FileMonitor` (inotify) refreshes on changes.

> ⚠️ **Known bugs**: See "Desktop Icons — May Be Buggy" above.

### 5. Pausing
Window state polled in-process; maximized/fullscreen window pauses playback, dropping CPU to near zero.

### 6. Screens
`xrandr` lists outputs, changes resolutions (10-second confirmation). Wallpaper rebuilds on layout change.

### 7. Resilience
If `xfdesktop` crashes (common on screen layout changes), Xalive restarts it and rebuilds the icon layer every 2 seconds.

---

## 📊 Comparison

| Feature | Xalive Wallpaper | [Hidamari](https://github.com/jeffshee/hidamari) | [Komorebi](https://github.com/cheesecakeufo/komorebi) |
|---------|------------------|--------------------------------------------------|------------------------------------------------------|
| Packaging | `.deb`, Arch, AppImage, script (no Flatpak) | Flatpak (Flathub), unofficial AUR | `.deb` installer |
| Display server | X11 only | X11 + GNOME Wayland | X11 |
| Video backend | mpv | VLC or mpv | GStreamer |
| Web page wallpapers | **Yes** (HTML, JS, audio, interaction) | Yes | No |
| linux-wallpaper-engine renderer | **Yes** | No | No |
| Own desktop icons | Yes, resizable, grid snap (XFCE) | No | Desktop widgets |
| Per-monitor videos/resolution | Yes | Multi-monitor | Limited |
| Pause on maximized window | Yes | Yes (X11) | No |
| Built-in downloader | Yes (MoeWalls, MotionBGs, Archive) | No | No |
| Wallpaper Engine Workshop | **Yes** (dual renderer) | No | No |
| Maintenance | Hobby, AI-assisted | Active | No commits since 2018 |

*Summary based on public descriptions; check project pages for current details.*

---

## 🎯 Current Scope & Limitations

- **X11 only**; Wayland not supported
- One mpv process per monitor for native videos; HTML wallpapers use WebKitGTK or linux-wallpaper-engine
- Transparent icons require XFCE compositor enabled
- Desktop icon layer has known bugs (see above)
- linux-wallpaper-engine renderer requires separate installation
- Steam Workshop requires Steam client running for QR sign-in
- No window-minimize icons, removable devices, or special desktop icons (Home/Trash/FS)

---

## 🎨 Interface Inspiration & Credits

The dark sidebar-based interface draws inspiration from **[Waywallen](https://github.com/Aniknovus/Waywallen)** — a Wayland wallpaper utility with a similar clean, panel-driven design.

**Critical credit to [linux-wallpaper-engine](https://github.com/Almamu/linux-wallpaperengine)** — without this project, Wallpaper Engine scenes (shaders, particles, audio-reactive effects, compute shaders) would not work on Linux at all. Xalive integrates it as an optional renderer for maximum scene compatibility. If you use Workshop scenes, thank the linux-wallpaper-engine authors.

---

## 📄 License

[MIT](LICENSE) — use, modify, share freely.

---

## 🙏 Acknowledgments

- [mpv](https://mpv.io/) — video playback
- [WebKitGTK](https://webkitgtk.org/) — web rendering
- [linux-wallpaper-engine](https://github.com/ijeomah/linux-wallpaper-engine) — Wallpaper Engine scene renderer
- [Wallpaper Engine](https://store.steampowered.com/app/431960/Wallpaper_Engine/) — workshop content
- GTK, GLib, PyGObject — UI toolkit
- AI assistance (GitHub Copilot) — development partner