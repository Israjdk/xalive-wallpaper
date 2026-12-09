# Changelog

## 1.4.0 — 2026-12-07

### Added

- **linux-wallpaper-engine renderer integration** — optional dual-renderer mode for Wallpaper Engine scenes. Choose between Xalive's native WebKitGTK renderer or the upstream linux-wallpaper-engine (Chromium-based) for maximum scene compatibility (shaders, particles, audio-reactive effects, compute shaders).
- **Per-wallpaper renderer selection** in Workshop tab — toggle between renderers for each subscribed item.
- **Waywallen-inspired interface** — dark sidebar-based UI with wallpaper preview panel, previous/next controls, and modular tab structure (Library, Workshop, Settings, Download, Browser).
- **Desktop Icons bug notice** — explicit warning in Settings and documentation about known issues (grid snapping on multi-DPI, context menu quirks, missing special icons).
- **New showcase media** — 6 GIF demonstrations covering video scenes, web desktop, filters, smooth transitions, Workshop subscription, and video previews.

### Changed

- Updated packaging: `linux-wallpaper-engine` added as recommended (Debian) / optional (Arch) dependency.
- README completely reorganized with technical deep-dives on both renderers, workspace persistence, and icon layer architecture.
- Credits corrected: Waywallen (waywallen/waywallen) and linux-wallpaper-engine (Almamu/linux-wallpaperengine).

### Fixed

- Steam Workshop authentication flow stability improvements.
- Web wallpaper video loop handling for WebM files (native ended event vs GStreamer premature seeks).

### Note on Packaging

- The Debian package (`xalive_1.4.0_all.deb`) and the Arch package (`xalive-1.4.0-1-any.pkg.tar.zst`) are attached to the `v1.4.0` release. The `.deb` can be assembled without `dpkg-deb` through `packaging/build_deb.py`, so it also builds on Arch hosts.
- The AppImage is not part of this release: `appimage-builder` is not available on the build host. It can still be produced with `packaging/build-appimage.sh 1.4.0` on a Debian/Ubuntu machine.

## 1.3.0 — 2026-12-06

### Added

- Wallpaper Engine Web/HTML wallpapers rendered with WebKitGTK, including
  JavaScript animation, audio, and interactive page controls.
- Workspace switching that preserves the web page instance. Leaving hides and
  mutes the page; returning restores its media position and interactive state
  when resume-on-desktop-switch is enabled.
- Support for both WebKitGTK 4.1 and 4.0 in the web renderer.
- Regression coverage for natural video loops and web wallpaper suspension,
  resumption, and workspace monitoring.

### Fixed

- Muted full-screen background videos no longer restart several seconds before
  their actual duration because of WebKitGTK/GStreamer native segment looping.
  They now reach the real end-of-stream event before restarting.
- Removed the artificial canvas crossfade between video loops. The wallpaper's
  own final and initial frames are displayed without an added blend.
- Returning to a workspace with no other active wallpaper no longer disables the
  desktop watcher needed to restore the web wallpaper.
- Explicitly stopping or quitting also cleans up web pages hidden on another
  workspace.

### Packaging and documentation

- Debian, Arch, AppImage, wheel, and per-user installs include the `core/` and
  `sources/` runtime modules required for web wallpapers.
- Release CI runs the complete test suite and verifies that packaged artifacts
  contain the web renderer and its dependencies.
- Updated the feature comparison, Workshop support, workspace behavior,
  requirements, and installation examples for 1.3.0.

## 1.2.0 — 2026-12-04

### Added

- Native Steam Workshop Explore with QR-code sign-in, item details, tags,
  subscription statistics, and subscription through the Steam client.
- Persistent Steam web sessions in a private local store, so a valid session
  does not require scanning the QR code again on every launch.
- Animated previews for Steam items that provide them, generated previews for
  installed subscribed videos, and a selected-item preview. Static or
  unavailable previews are handled explicitly; off-screen animations pause.
- Workshop thumbnail-cache controls to disable, inspect, and clear the cache.
- Compact Workshop navigation and a multi-column gallery with square cards and
  centered 4:3 previews.
- Previous/next wallpaper navigation and an animated preview in the selection
  panel, plus fullscreen controls with F11/Escape.
- Safer monitor handling: inactive outputs are not enabled or used for
  wallpaper windows, and monitor changes rebuild the wallpaper layers.
- An x86_64 AppImage, plus GitHub Actions builds for AppImage, Debian, and Arch
  packages on releases.
- Regression tests for Workshop sessions and navigation, animated previews,
  fullscreen behavior, monitor safety, and preview caching.

### Changed

- Steam Workshop browsing uses a native gallery instead of the former Search
  flow. Subscribing hands the download off to Steam and Wallpaper Engine.
- The Workshop sidebar entry opens a dropdown for Subscribed and Explore;
  those controls no longer take up space in the page header.
- Wallpaper windows use X11 desktop-window stacking so they stay behind normal
  applications without acting as docks or changing the display layout.

### Compatibility

- Tested on CachyOS, with distribution-specific issues fixed. Linux Mint XFCE
  (X11) is also expected to work well.

### Removed

- The Steam API-key setup and SteamCMD username/password/direct-download flow.
  Xalive no longer downloads Workshop items itself; Steam and Wallpaper Engine
  handle downloads after subscription.

Old SteamCMD password and session files from earlier versions are left
untouched; this version no longer reads or uses them.
