# Changelog

All notable changes to Steam Audio Isolator will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.2] - 2027-01-01

### Fixed
- Permanent and temporary source exclusions now ignore the `(audio stream #N)` suffix, so excluding an app covers streams it opens later. Existing numbered exclusion entries are migrated to the app-level name.

## [0.5.1] - 2026-10-24

### Changed
- The Current Routes table now updates only when the detected route list changes. Background polling still runs on the source-detection interval, but it no longer rebuilds the table or rewrites the status line every few seconds. **Refresh now** reports the result even when nothing changed.
- Rewrote the README around the real UI and workflow: five tabs, Current Routes as a section, exclusions, focus mode, profiles, tray/quit behavior, settings defaults, and limitations. Refreshed the main and Settings screenshots.

### Fixed
- Long explanatory labels in Settings (including the Flatpak login-startup hint) and the window header note now wrap instead of being clipped at the right edge.

## [0.5.0] - 2026-10-24

### Changed
- Hovering a source now shows an interactive popover (instead of a native tooltip). For system/output sources the audio-loop warning is collapsed with a "More ▸" button that expands the full message in place; the popover is a child of the main window so it positions reliably on Wayland and stays clickable.

## [0.4.1] - 2026-10-24

### Fixed
- Flatpak: install the bundled PipeWire 1.6.10 client library into `/app/lib` instead of `/app/lib64`, which the Flatpak loader does not search. `pw-dump` / `pw-cli` now use the bundled 1.6.10 library rather than the runtime's 1.4.9.

## [0.4.0] - 2026-10-23

### Added
- Sticky source exclusions: unchecking an auto-routed source now disconnects it from Steam immediately and excludes it temporarily (until the source/process is rediscovered). Right-click an excluded source to include it again, or use the right-click menu for a permanent exclusion.
- Multi-game routing preference: choose between routing all selected games or a single focused game when multiple games are active. Focus mode supports an optional preferred game title and otherwise falls back to the newest active game process.

### Fixed
- PyQt6 checkbox handling: `stateChanged` emits an integer, so manual checks were compared against `Qt.CheckState.Checked` incorrectly and could be treated as unchecks. The comparison now uses the enum value.
- Source context menus now use `QMenu.exec()` instead of `popup()`. In PyQt6 a local menu passed to `popup()` is garbage-collected immediately, so the right-click exclusion options never appeared.
- Game detection now resolves missing process metadata from the PipeWire **Client** object (`client.id`). Wine/Proton streams connect directly to libpipewire and often expose `application.process.binary`/`id` only on the client, not on the node; this restores game classification and PID/AppID lookups for those streams.
- Wine/Proton streams that expose only `application.name` (no `application.process.binary`/PID), such as `One Million Coins.exe`, are now classified as games instead of applications, so game selection and auto-apply work.
- Current Routes channel labels now use the port's real `audio.channel` (FL/FR) instead of port-ID parity; Wine output ports are both odd, which previously labelled both channels as "Right".
- Audio sources and Steam destinations no longer disappear when the bundled PipeWire 1.2.7 client talks to a newer host daemon. `pw-dump` emits unkeyed param entries in that case (invalid JSON); parsing now repairs those entries instead of returning an empty graph.
- Application log is now rotated (10 MB × 3 backups) instead of growing without bound.
- Login autostart portal call no longer fails with portal argument type errors. The Flatpak `RequestBackground` call now uses typed `GLib.Variant` values so the portal receives the required `(sa{sv})` signature and `commandline` is sent as `as`.
- Start minimized to tray now works when the desktop tray host is hidden or initializes late at session start; tray icon setup no longer bails out early, and startup/close minimize logic no longer depends on immediate tray visibility.

### Changed
- Long audio source names are elided with an ellipsis so the window can be narrowed. The full name is shown in the hover tooltip after the normal Qt delay, and exclusion state is now a right-aligned badge so it remains visible when the name is truncated.
- Audio Routing tab is more compact: condensed instructions with details in the tooltip, source type headers instead of nested group boxes, and a single header row for Current Routes.
- Window size/position and the sources/routes splitter position are now persisted across restarts, so an expanded window stays expanded.
- Migrated the GUI from PyQt5 5.15 to **PyQt6 6.11** (scoped Qt enums, `QAction` moved to `QtGui`, `exec()`, stricter `QBrush` arguments, QtDBus portal calls).
- Flatpak runtime updated from the end-of-life Freedesktop **24.08** to **25.08** (Python 3.13), and the bundled PipeWire client from **1.2.7** to **1.6.10** so it matches current host daemons.
- Removed the unmaintained `pydbus`/PyGObject dependency. Login autostart now calls `org.freedesktop.portal.Background` directly over QtDBus with a properly typed `a{sv}` options map.
- Flathub manifest moved to `org.kde.Platform`/`Sdk` **6.11** with `com.riverbankcomputing.PyQt.BaseApp` **6.11**; `python3-deps.yml` now only pins `darkdetect`.
- Minimum Python raised to 3.10 (PyQt6 requirement); Pillow dev dependency updated.
- Moved Current Routes from a standalone tab into a dedicated section on the Audio Routing tab, keeping the same auto-refresh and manual refresh behavior.
- Audio Routing tab now uses a vertical splitter between Available Audio Sources and Current Routes so both sections stay usable on smaller window heights.

## [0.3.15] - 2026-04-10

### Changed
- Game source labels are now more robust under Steam + Proton/Wine: generic stream names (for example, "Audio Stream #1") are replaced with best-effort game titles using Steam AppID/appmanifest lookup, process command-line hints, and safer fallbacks.
- Project policy is now explicitly Flatpak-first: CI Flatpak builds run on every push and pull request, issue reporting defaults to Flatpak installs, and standalone binary build guidance has been removed from user/developer docs.
- `build.sh` now mirrors the SinkSwitch-style Flatpak workflow: default build+install, `--clean`/`-c`, optional `STEAM_AUDIO_ISOLATOR_FLATPAK_BUILDER_OPTS`, and optional `--bundle-install` for one-command bundle build+reinstall.
- Removed `build-and-run.sh`; use `./build.sh` followed by `flatpak run io.github.crashman79.steam-audio-isolator` (or `run-build.sh` alias).
- About tab now shows a build timestamp in addition to version; `build.sh` stamps the timestamp for each build.

## [0.3.11] - 2026-03-30

### Added
- About **Updates** for Flatpak: GitHub Releases check; message explains `flatpak update` for Flathub; **Open GitHub release page**; `finish-args` include `--share=network`.
- **Flatpak** (`flatpak/io.github.crashman79.steam-audio-isolator.yml`): Freedesktop Platform 24.08, `branch: stable`, bundled PipeWire 1.2.7 for `pw-cli`/`pw-dump`, host `xdg-run/pipewire-0`, XDG config/cache/data; desktop + AppStream; hicolor icons 16–256px; no `QT_QPA_PLATFORM` override when `FLATPAK_ID` is set. CI: `steam-audio-isolator-x86_64.flatpak` on PR/main; tagged releases upload the same bundle and sync AppStream `<release>`. Publishing docs and [Flathub submission](https://docs.flathub.org/docs/for-app-authors/submission) pointers in `flatpak/README.md`. Settings: Flatpak-specific help; hide “Copy to ~/.local/bin”.
- **Portable release** `steam-audio-isolator-linux-x86_64-portable.tar.gz`: venv + launcher script (no PyInstaller).

### Fixed
- **Linux / Wayland:** set `QT_QPA_PLATFORM=wayland;xcb` before Qt when `WAYLAND_DISPLAY` is set (PyInstaller / venv) to reduce Qt5XcbQpa + libxkbcommon SEGVs; `STEAM_AUDIO_FORCE_QT_XCB=1` to skip. Flatpak does not set this override.
- Bump PyQt5 to 5.15.11.
- **Autostart / menu** for portable launcher: `STEAM_AUDIO_ISOLATOR_LAUNCHER` for desktop entries.

## [0.3.10] - 2026-03-28

### Fixed
- Auto-update “Restart to apply”: wait for the single-instance lock to release before copying and launching the new binary, so the updated app starts instead of exiting as a duplicate instance.

## [0.3.9] - 2026-03-28

### Added
- Tray notification when auto-routing succeeds or fails (includes game names)
- `run-build.sh`: clean build and run the onefile binary
- Current Routes tab: table of active links (source, node, channel, link id) with periodic refresh (same interval as source auto-detect) and Refresh now

### Changed
- Steam recording node: pick the correct PipeWire node (input ports / Stream/Input) instead of the first `application.name` match; refresh before routing
- Auto-apply: startup path when games already running; align `auto_apply_games` default with settings; status text fixes
- Game detection: FMOD/Wwise middleware, `steamapps/common/` paths, clearer labels from process binary when FMOD hides the title
- Main window: center on work area under cursor (multi-monitor); smaller default size and resizable width (no wide graph minimum)
- `build.sh`: create/use `.venv` and `python -m pip` for Arch/PEP 668
- README: match routes table and settings (no icon cache)

### Removed
- Routes diagram / game icons in Current Routes
- Icon cache (`IconCache`), Settings preload/clear cache controls, and `~/.cache/.../icons` usage

## [0.3.8] - 2025-03-17

### Fixed
- Theme "System": use Qt palette as fallback on Linux so dark mode is detected on KDE/other desktops (darkdetect only checks GNOME gsettings)

## [0.3.7] - 2025-03-17

### Changed
- CI: Set version from tag before build so release binary matches tag (e.g. v0.3.7 → shows 0.3.7)
- .gitignore: clarify build/ and dist/ are CI-only

## [0.3.4] - 2025-03-17

### Changed
- Version bump to test updater (spawn-helper-then-exit restart flow)

## [0.3.3] - 2025-03-17

### Fixed
- Application menu and autostart desktop entries use full path for Icon= so DE does not fall back to Steam icon

## [0.3.2] - 2025-03-17

### Added
- Install app icon to ~/.local/share/icons/hicolor when enabling application menu (Icon=steam-audio-isolator resolves)

### Changed
- Auto-update: use updater-helper script (exit → copy .new over binary → exec) so app reopens after restart; removed --replace-and-run
- generate_icon.py uses Pillow only (no PyQt5); create_app_icon scales for multiple sizes

## [0.3.1] - 2025-03-17

### Changed
- Version bump to test in-app update process

## [0.3.0] - 2025-03-17

### Added
- Auto-update: Check for updates, download, and restart-to-apply from About tab (built binary only)
- Replace-and-run flow: new binary overwrites old in place and restarts (no separate installer)
- GitHub Release asset `steam-audio-isolator` for updater; workflow uploads binary and tarball
- Tray launch notification when app starts minimized or is minimized to tray
- QToolTip styling in theme (padding, border, max-width) for consistent tooltips

### Changed
- Wayland: skip activateWindow/raise_ when showing from tray to avoid qt.qpa.wayland warning
- Settings save shows success or per-option errors (e.g. application menu / autostart creation failed)
- Add to application menu / Start at login checkboxes sync from actual desktop files on load
- Stale update cleanup: only remove .new file when not running from it

## [0.2.0] - 2025-03-17

### Added
- Standalone binary flow: no install step; run binary, app manages config
- Settings: "Add to application menu" and "Start when I log in" (app writes desktop/autostart)
- Settings: "Copy to ~/.local/bin" to install binary to PATH-friendly location
- One-time first-run prompt to install to ~/.local/bin when running from elsewhere
- Self-install to ~/.local/bin when enabling menu/autostart (avoids paths with spaces)
- Quoted Exec in desktop files when path contains spaces (fixes launcher when path has spaces)

### Changed
- Release tarball contains only binary + README (no install.sh)
- Replaced Unicode symbols in UI with ASCII-safe text (fixes broken icons on some systems)
- README: install instructions use chmod +x and run binary; menu/autostart via Settings

### Removed
- run.sh (run the binary directly or from menu)
- install.sh from release package

## [0.1.9] - 2025-12-21

### Added
- Screenshots section in README with detailed visual examples:
  - Main window with multi-channel game audio detection
  - In-app routing diagram visualization
  - Settings panel with icon cache management
  - qpwgraph before/after routing comparison showing PipeWire-level audio flow
- Persistent disk cache for application icons at `~/.cache/steam-audio-isolator/icons/`
- Steam library cache integration for game icons with app name to app ID mapping
- Automatic parsing of Steam app manifests from all library locations (supports multiple Steam libraries)
- Icon cache management in Settings tab with preload and clear cache buttons
- Support for both old and new Steam icon cache formats (hash-based directories)

### Fixed
- Fixed crash on startup due to missing PyQt5 import (`QGraphicsPolygonItem` and `QPolygonF`)
- Fixed diagram scrolling - routes view now has fixed size and never grows/shrinks
- Reduced console debug output spam (DEBUG logging only in log file, INFO on console)
- Duplicate line in icon retrieval causing potential issues
- Fixed crash in cache clearing functionality with proper error handling
- IndentationError in controller.py from duplicate line

### Changed
- README clarified to consistently use "Steam Game Recording" instead of just "Steam"
- Removed version/release notes from README header (belongs in changelog)
- Improved performance by reducing console logging overhead
- Increased diagram size by 30% for better visibility
- Removed margins from diagram view to maximize available space
- Redesigned diagram layout: Steam Game Recording icon centered with sources alternating on left/right sides
- Improved labels to show full descriptive names including media.name (e.g., "SCUM (audio stream #1)")
- Enhanced icon caching: Icons now persist to disk and reload instantly on next launch
- Settings dialog now displays cache statistics (number of icons, total size)
- Preload icons feature shows progress dialog with error handling for individual failures

## [0.1.8] - 2025-12-21

### Fixed
- **Critical fix**: Audio output devices (speakers, Bluetooth) now shown in "System" category
  - Bluetooth earbuds/headphones and analog speakers appear under "System Sources"
  - System sources are NEVER auto-selected to prevent accidental routing loops
  - Users can manually select system devices if needed (with warning tooltip)
  - Validation warns when routing system/output devices but allows it
- **Critical fix**: Game audio now properly continues to play through speakers when routing is applied
  - Added `link.passive=true` and `link.dont-remix=true` properties to PipeWire link creation
  - These properties allow audio to flow to multiple outputs simultaneously
  - Game audio now correctly has TWO connections: game→speakers (playback) AND game→Steam (recording)
  - Only sink→Steam connection is removed to prevent ALL system audio from being recorded

### Changed
- Routing logic no longer disconnects game→sink connections - uses passive links instead
- System category now includes output devices, Bluetooth devices, and Steam internal processes
- System sources shown with warning tooltips about potential audio loops

### Added
- Version number now displayed in About tab (removed from window title for cleaner UI)
- Shows current version (v0.1.8) for troubleshooting

## [0.1.7] - 2025-12-20

### Fixed
- **Critical fix**: Audio sink (speakers) now properly disconnected from Steam during routing
  - Previously hardcoded audio sink node ID (66), now dynamically detected
  - Fixes issue where system audio leaked into Steam recordings
  - Properly removes all three interfering routes: game→sink, sink→Steam, game→Steam
- Route diagram no longer drifts or changes size when refreshing
- Steam game icons now display correctly (uses Qt icon theme to find steam_icon_* files)
- Wine/Proton games without Steam icons now show colored fallback instead of generic Wine icon
- Internal/monitoring streams (e.g. Bluetooth monitoring) now filtered out and won't be auto-selected

### Changed
- **Auto-apply routing disabled by default** - users must now manually click "Apply Routing"
  - Games are still auto-detected and pre-selected in the list
  - This prevents unwanted automatic routing changes
  - Added checkbox in Settings to enable auto-apply if desired
- Diagram reduced by 20% for more compact display
- Routing instructions now update dynamically based on auto-apply setting

### Added
- Auto-apply routing setting in preferences (Settings tab)
- Dynamic instruction text on routing tab that reflects current auto-apply state

## [0.1.5] - 2025-12-18

### Added
- **Release automation**: New `release.sh` script for automated version bumping across all files
  - Automatically updates version in `setup.py`, `steam_pipewire/__init__.py`, and CHANGELOG.md
  - Creates git commit and annotated tag with proper formatting
  - Validates version format (X.Y.Z) before proceeding
- **Changelog in releases**: Build process now includes version-specific CHANGELOG.md in release tarball
- **Enhanced GitHub Actions**: Workflow automatically extracts changelog section for GitHub release notes

### Changed
- `build_release.sh` now extracts and includes the appropriate changelog version in the release
- GitHub Actions workflow improved to parse and display changelog in release notes

## [0.1.4] - 2025-12-18

### Fixed
- Fixed release installer script not being executable when extracted from tarball
- Fixed stray chmod command appearing in generated install.sh during build

## [0.1.3] - 2025-12-18

### Added
- **Routes visualization diagram**: Visual representation of audio routing to Steam with icons, numbered badges for multiple sources, and curved connection lines
- Diagram displays in "Current Routes" tab showing how audio sources connect to Steam Game Recording

### Fixed
- Removed accidental text paste on line 94 in main_window.py
- Fixed routes diagram visualization scrollbar appearing unnecessarily

### Fixed
- **Discord detection**: Discord now correctly categorized as "Communication" instead of "Browser"
  - Discord appears as "Chromium" in app name but binary is "Discord"
  - WEBRTC VoiceEngine streams now also detected as Discord
- **Vivaldi detection**: Vivaldi browser now properly detected
  - Binary is "vivaldi-bin" which is now in detection list
- **Detection priority**: Communication apps (Discord, Slack) checked before browsers to prevent Electron app misidentification

### Added
- Expanded browser detection: vivaldi, safari, epiphany, falkon, midori, qutebrowser
- Expanded communication apps: element, signal, whatsapp, skype, mumble, teamspeak
- Binary name checking for more reliable app categorization

## [0.1.0] - 2024-12-16

### Added
- Initial public release
- Real-time PipeWire audio source detection
- Intelligent source categorization (Game, Browser, System, Communication, Application)
- Direct node-to-node audio routing via pw-cli
- Route management (view, apply, disconnect)
- System information and debugging view
- Standalone binary with desktop integration
- Automated GitHub Actions build and release
- Issue templates for bug reports, feature requests, and help

### Game Detection Features
- Wine/Proton game detection (.exe, wine64-preloader)
- Steam runtime container detection (pressure-vessel, steam-runtime, reaper)
- Native Linux game detection (.x86_64, .x86, .bin, .sh with Steam path checking)
- Media role hints (media.role=game or production)
- Smart filtering of Steam's own processes (steamwebhelper, gameoverlayui)

### Browser Detection
- Firefox, Chromium, Chrome, Opera, Brave, Edge support

### Communication Apps
- Discord, Slack, Zoom, Telegram, Teams detection

[Unreleased]: https://github.com/crashman79/steam-audio-isolator/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/crashman79/steam-audio-isolator/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/crashman79/steam-audio-isolator/releases/tag/v0.1.0
