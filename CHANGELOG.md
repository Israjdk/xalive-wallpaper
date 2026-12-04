# Changelog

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
