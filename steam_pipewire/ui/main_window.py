#!/usr/bin/env python3
"""Main application window for Steam Audio Isolator"""

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QCheckBox, QScrollArea, QGroupBox,
    QFileDialog, QMessageBox, QComboBox, QListWidget, QListWidgetItem,
    QTabWidget, QTextEdit, QSpinBox, QLineEdit, QSystemTrayIcon, QMenu,
    QApplication, QSizePolicy, QTableWidget, QTableWidgetItem, QHeaderView,
    QSplitter, QAbstractItemView, QStyle, QStyleOptionButton,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QByteArray, QSize
from PyQt6.QtGui import (
    QAction, QColor, QFont, QKeySequence, QIcon, QPixmap, QPainter, QPen, QBrush, QPainterPath,
    QGuiApplication, QCursor,
)
from pathlib import Path
import os
from steam_pipewire.pipewire.source_detector import SourceDetector
from steam_pipewire.pipewire.controller import PipeWireController
from steam_pipewire.utils.config import ConfigManager, canonical_source_name, flatpak_app_id
from steam_pipewire.utils.xdg_paths import app_cache_dir, xdg_data_home
from steam_pipewire.ui.theme import ThemeManager, Theme


class ElidedCheckBox(QCheckBox):
    """Checkbox whose visible text is elided with an ellipsis when space is tight.

    The full text is retained for the interactive hover popover (SourceTooltip),
    so hovering reveals the complete name after a short delay.
    """

    # Emitted when the mouse enters/leaves the checkbox (drives the popover).
    hovered = pyqtSignal()
    unhovered = pyqtSignal()

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(120)

    def setText(self, text: str) -> None:
        self._full_text = text
        super().setText(text)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return QSize(120, hint.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        text_rect = self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxContents, option, self
        )
        option.text = self.fontMetrics().elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            max(0, text_rect.width()),
        )
        self.style().drawControl(
            QStyle.ControlElement.CE_CheckBox, option, painter, self
        )

    def enterEvent(self, event):
        self.hovered.emit()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.unhovered.emit()
        super().leaveEvent(event)


class SourceTooltip(QWidget):
    """Interactive hover popover anchored under a source row.

    Native Qt tooltips cannot be clicked, and on Wayland a separate popup
    window cannot be reliably positioned, so this widget lives *inside* the
    main window (the same surface) and is moved in window-local coordinates.
    For system/output sources it shows a collapsible warning with a
    "More ▸" button that expands the message in place.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._expanded = False
        self._anchor = None
        self._parent_window = None
        self.setObjectName("SourceTooltip")
        self.setStyleSheet(
            "QWidget#SourceTooltip{"
            "background:#2b2b2b;border:1px solid #666;border-radius:6px;"
            "}"
        )
        self._build_ui()
        self.hide()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight:bold;font-size:12px;color:#f0f0f0;")
        self.subtitle = QLabel()
        self.subtitle.setWordWrap(True)
        self.subtitle.setStyleSheet("font-size:11px;color:#bdbdbd;")
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size:11px;color:#f0ad4e;")
        self.status_label.hide()

        self.warn_button = QPushButton()
        self.warn_button.setFlat(True)
        self.warn_button.setStyleSheet(
            "QPushButton{text-align:left;color:#ff6b6b;font-size:11px;"
            "border:none;padding:0;}"
            "QPushButton:hover{color:#ff8f8f;}"
        )
        self.warn_button.clicked.connect(self._toggle_warn)
        self.warn_button.hide()

        self.warn_text = QLabel()
        self.warn_text.setWordWrap(True)
        self.warn_text.setText(self._WARN_DETAIL)
        self.warn_text.setStyleSheet("font-size:11px;color:#ff8f8f;")
        self.warn_text.hide()

        self.hint_label = QLabel()
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("font-size:10px;color:#9e9e9e;")

        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addWidget(self.status_label)
        layout.addWidget(self.warn_button)
        layout.addWidget(self.warn_text)
        layout.addWidget(self.hint_label)

    _WARN_DETAIL = (
        "Routing this source into Steam's recording input can create a feedback "
        "loop: the audio you hear (speakers/headphones) is fed back into the "
        "capture stream. This may cause echo, distorted sound, or unexpected "
        "behavior. Only enable this if you intentionally want to record system "
        "output."
    )

    def _toggle_warn(self):
        self._set_expanded(not self._expanded)

    def _set_expanded(self, expanded):
        self._expanded = expanded
        self.warn_text.setVisible(expanded)
        self.warn_button.setText(
            "⚠ System/output device — details ▾"
            if expanded
            else "⚠ System/output device — more ▸"
        )
        self.adjustSize()
        if self.isVisible() and self._parent_window is not None:
            self._parent_window._reposition_tooltip()

    def show_for(self, data, anchor_widget, parent_window):
        self.title.setText(data["name"])
        self.subtitle.setText(f"App: {data['app_name']}")
        if data.get("status_text"):
            self.status_label.setText(
                f"{data['status_text']} — {data['status_tip']}. "
                "Re-check to include again."
            )
            self.status_label.show()
        else:
            self.status_label.hide()
        if data.get("is_system"):
            self.warn_button.show()
            self._set_expanded(False)
            self.hint_label.setText("Right-click to exclude this source.")
        else:
            self.warn_button.hide()
            self.warn_text.hide()
            self.hint_label.setText(
                "Right-click for permanent/temporary exclusion."
            )
        self.adjustSize()
        self._anchor = anchor_widget
        self._parent_window = parent_window
        parent_window._position_tooltip_for(self, anchor_widget)
        self.raise_()
        self.show()

    def enterEvent(self, event):
        if self._parent_window is not None:
            self._parent_window._cancel_tooltip_hide()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._parent_window is not None:
            self._parent_window._schedule_tooltip_hide()
        super().leaveEvent(event)


class SourceDetectorThread(QThread):
    """Worker thread for detecting audio sources"""
    sources_found = pyqtSignal(list)
    error_occurred = pyqtSignal(str)
    
    def __init__(self, detector=None):
        super().__init__()
        self.detector = detector or SourceDetector()

    def run(self):
        """Run source detection in background"""
        try:
            sources = self.detector.get_audio_sources()
            self.sources_found.emit(sources)
        except Exception as e:
            self.error_occurred.emit(str(e))


class RouteRefreshThread(QThread):
    """Worker thread for refreshing routes without blocking UI"""
    routes_updated = pyqtSignal(list)
    error_occurred = pyqtSignal(str)
    
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
    
    def run(self):
        """Refresh routes in background"""
        try:
            routes = self.controller.get_current_routes()
            self.routes_updated.emit(routes)
        except Exception as e:
            self.error_occurred.emit(str(e))


class UpdateCheckThread(QThread):
    """Worker thread for update check"""
    result = pyqtSignal(bool, str, object, object, object)  # success, message, tag, download_url, release_page_url

    def run(self):
        try:
            import os
            from steam_pipewire.utils import updater
            from steam_pipewire import __version__
            # For testing: set STEAM_AUDIO_ISOLATOR_FAKE_VERSION=0.1.0 to simulate "update available"
            current = os.environ.get("STEAM_AUDIO_ISOLATOR_FAKE_VERSION") or __version__
            r = updater.check_for_updates(current)
            self.result.emit(*r)
        except Exception as e:
            self.result.emit(False, str(e), None, None, None)


class DownloadUpdateThread(QThread):
    """Worker thread for downloading update binary"""
    result = pyqtSignal(bool, str)

    def __init__(self, download_url: str):
        super().__init__()
        self.download_url = download_url

    def run(self):
        try:
            from steam_pipewire.utils import updater
            r = updater.download_update(self.download_url)
            self.result.emit(*r)
        except Exception as e:
            self.result.emit(False, str(e))


class SettingsDialog(QWidget):
    """Settings/Preferences dialog"""
    settings_changed = pyqtSignal(dict)
    
    def __init__(self, config: 'ConfigManager', parent=None, exec_path=None):
        super().__init__(parent)
        self.config = config
        self._exec_path = exec_path or ""
        self.settings = config.load_settings()
        # Sync menu/autostart from actual files so UI reflects reality
        if config.is_flatpak():
            self.settings['add_to_app_menu'] = False
            # start_at_login: user preference + portal (not host autostart file)
        else:
            self.settings['add_to_app_menu'] = config.is_desktop_entry_enabled()
            self.settings['start_at_login'] = config.is_autostart_enabled()
        self._portal_login_snapshot = (
            self.settings.get("start_at_login", False),
            self.settings.get("start_minimized_to_tray", False),
        )
        self.init_ui()
    
    def init_ui(self):
        """Initialize settings UI (two columns)"""
        main_layout = QVBoxLayout()
        main_layout.setSpacing(15)
        columns = QHBoxLayout()
        columns.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(15)
        right = QVBoxLayout()
        right.setSpacing(15)
        
        # --- Left column ---
        # Theme selection
        theme_group = QGroupBox("Appearance")
        theme_layout = QHBoxLayout()
        theme_layout.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Light", "Dark", "System"])
        current_theme = self.settings.get('theme', 'system')
        theme_index = {"light": 0, "dark": 1, "system": 2}.get(current_theme.lower(), 2)
        self.theme_combo.setCurrentIndex(theme_index)
        self.theme_combo.setToolTip(
            "System uses your desktop Qt style and palette (Flatpak needs session D-Bus access). "
            "Light/Dark use the built-in Fusion look."
        )
        self.theme_combo.currentIndexChanged.connect(self._on_settings_changed)
        theme_layout.addWidget(self.theme_combo)
        theme_layout.addStretch()
        theme_group.setLayout(theme_layout)
        left.addWidget(theme_group)
        
        # Restore on close
        restore_group = QGroupBox("On Application Close")
        restore_layout = QVBoxLayout()
        self.restore_checkbox = QCheckBox("Restore default sink routing when app closes")
        self.restore_checkbox.setChecked(self.settings.get('restore_default_on_close', True))
        self.restore_checkbox.stateChanged.connect(self._on_settings_changed)
        restore_layout.addWidget(self.restore_checkbox)
        restore_layout.addWidget(QLabel(
            "When enabled, closing the app will disconnect game audio from Steam\n"
            "and reconnect the system audio sink (restoring default behavior)."
        ))
        self.prompt_checkbox = QCheckBox("Show confirmation dialog when closing")
        self.prompt_checkbox.setChecked(self.settings.get('prompt_on_close', True))
        self.prompt_checkbox.stateChanged.connect(self._on_settings_changed)
        restore_layout.addWidget(self.prompt_checkbox)
        restore_layout.addWidget(QLabel(
            "When enabled, a confirmation dialog appears before closing the application."
        ))
        restore_group.setLayout(restore_layout)
        left.addWidget(restore_group)
        
        # Auto-detect interval
        interval_group = QGroupBox("Source Auto-Detection")
        interval_layout = QVBoxLayout()
        
        # Auto-detect interval spinner
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Check for new audio sources every:"))
        self.interval_spinbox = QSpinBox()
        self.interval_spinbox.setMinimum(1)
        self.interval_spinbox.setMaximum(30)
        self.interval_spinbox.setValue(self.settings.get('auto_detect_interval', 3))
        self.interval_spinbox.setSuffix(" seconds")
        self.interval_spinbox.valueChanged.connect(self._on_settings_changed)
        interval_row.addWidget(self.interval_spinbox)
        interval_row.addStretch()
        interval_layout.addLayout(interval_row)
        
        # Auto-apply routing checkbox
        self.auto_apply_checkbox = QCheckBox("Automatically apply routing when new games are detected")
        self.auto_apply_checkbox.setChecked(self.settings.get('auto_apply_games', True))
        self.auto_apply_checkbox.stateChanged.connect(self._on_settings_changed)
        interval_layout.addWidget(self.auto_apply_checkbox)
        interval_layout.addWidget(QLabel(
            "When enabled, detected games will be automatically connected to Steam recording.\n"
            "When disabled, you must manually click 'Apply Routing' after games are detected."
        ))
        

        multi_game_row = QHBoxLayout()
        multi_game_row.addWidget(QLabel("When multiple games are selected:"))
        self.multi_game_mode_combo = QComboBox()
        self.multi_game_mode_combo.addItems([
            "Route all selected games",
            "Route one selected game (focus mode)",
        ])
        mode = (self.settings.get('multi_game_mode', 'all') or 'all').lower()
        self.multi_game_mode_combo.setCurrentIndex(1 if mode == 'single' else 0)
        self.multi_game_mode_combo.currentIndexChanged.connect(self._on_settings_changed)
        multi_game_row.addWidget(self.multi_game_mode_combo)
        multi_game_row.addStretch()
        interval_layout.addLayout(multi_game_row)

        preferred_row = QHBoxLayout()
        preferred_row.addWidget(QLabel("Preferred game title (optional):"))
        self.preferred_game_input = QLineEdit()
        self.preferred_game_input.setPlaceholderText("Exact game title from source list")
        self.preferred_game_input.setText(self.settings.get('preferred_game_name', ''))
        self.preferred_game_input.textChanged.connect(self._on_settings_changed)
        preferred_row.addWidget(self.preferred_game_input)
        interval_layout.addLayout(preferred_row)
        interval_layout.addWidget(QLabel(
            "Focus mode keeps only one game's audio connected when multiple games run.\n"
            "If Preferred game title is set and present, it wins; otherwise newest detected game is used."
        ))
        interval_group.setLayout(interval_layout)
        left.addWidget(interval_group)
        left.addStretch()
        
        # --- Right column ---
        # System tray
        tray_group = QGroupBox("System Tray")
        tray_layout = QVBoxLayout()
        self.tray_checkbox = QCheckBox("Minimize to system tray on close")
        self.tray_checkbox.setChecked(self.settings.get('minimize_to_tray', True))
        self.tray_checkbox.stateChanged.connect(self._on_settings_changed)
        tray_layout.addWidget(self.tray_checkbox)
        tray_layout.addWidget(QLabel(
            "When enabled, closing the window will minimize to tray.\n"
            "Use the tray menu to quit completely."
        ))
        self.start_minimized_checkbox = QCheckBox("Start minimized to tray")
        self.start_minimized_checkbox.setChecked(self.settings.get('start_minimized_to_tray', False))
        self.start_minimized_checkbox.stateChanged.connect(self._on_settings_changed)
        tray_layout.addWidget(self.start_minimized_checkbox)
        tray_layout.addWidget(QLabel("When enabled, the app will start with only the tray icon visible."))
        self.start_at_login_checkbox = QCheckBox(
            "Start when I log in (desktop portal)"
            if self.config.is_flatpak()
            else "Start Steam Audio Isolator when I log in"
        )
        self.start_at_login_checkbox.setChecked(self.settings.get("start_at_login", False))
        self.start_at_login_checkbox.stateChanged.connect(self._on_settings_changed)
        tray_layout.addWidget(self.start_at_login_checkbox)
        if self.config.is_flatpak():
            flatpak_hint = QLabel(
                "Flatpak: Save opens your desktop’s standard permission dialog (xdg-desktop-portal "
                "Background). Use this on KDE, GNOME, and other portal-enabled setups instead of a file "
                "inside the sandbox."
            )
            flatpak_hint.setWordWrap(True)
            tray_layout.addWidget(flatpak_hint)
        else:
            tray_layout.addWidget(QLabel(
                "When enabled, creates ~/.config/autostart/steam-audio-isolator.desktop. Click Save to apply."
            ))
        if self.config.is_flatpak():
            self.add_to_app_menu_checkbox = None
            self.copy_bin_status = None
        else:
            self.add_to_app_menu_checkbox = QCheckBox("Add to application menu")
            self.add_to_app_menu_checkbox.setChecked(self.settings.get('add_to_app_menu', False))
            self.add_to_app_menu_checkbox.stateChanged.connect(self._on_settings_changed)
            tray_layout.addWidget(self.add_to_app_menu_checkbox)
            tray_layout.addWidget(QLabel(
                "When enabled, creates ~/.local/share/applications/steam-audio-isolator.desktop "
                "(and copies the one-file binary to ~/.local/bin when needed). Click Save to apply."
            ))
            copy_bin_btn = QPushButton("Copy to ~/.local/bin")
            copy_bin_btn.setToolTip("Install the binary to a PATH-friendly location (standalone binary only)")
            copy_bin_btn.clicked.connect(self._on_copy_to_local_bin)
            tray_layout.addWidget(copy_bin_btn)
            self.copy_bin_status = QLabel("")
            self.copy_bin_status.setStyleSheet("font-size: 10px;")
            tray_layout.addWidget(self.copy_bin_status)
        tray_group.setLayout(tray_layout)
        right.addWidget(tray_group)
        right.addStretch()
        
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        main_layout.addLayout(columns)
        
        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self.save_settings)
        main_layout.addWidget(save_btn)
        
        self.setLayout(main_layout)
    
    def _on_settings_changed(self):
        """Handle settings changes"""
        # Enable save button or auto-save
        pass
    
    def save_settings(self):
        """Save current settings"""
        theme_map = {0: "light", 1: "dark", 2: "system"}
        
        self.settings['restore_default_on_close'] = self.restore_checkbox.isChecked()
        self.settings['prompt_on_close'] = self.prompt_checkbox.isChecked()
        self.settings['auto_detect_interval'] = self.interval_spinbox.value()
        self.settings['auto_apply_games'] = self.auto_apply_checkbox.isChecked()
        self.settings['multi_game_mode'] = 'single' if self.multi_game_mode_combo.currentIndex() == 1 else 'all'
        self.settings['preferred_game_name'] = self.preferred_game_input.text().strip()
        self.settings['minimize_to_tray'] = self.tray_checkbox.isChecked()
        self.settings['start_minimized_to_tray'] = self.start_minimized_checkbox.isChecked()
        self.settings['start_at_login'] = self.start_at_login_checkbox.isChecked()
        if self.config.is_flatpak():
            self.settings['add_to_app_menu'] = False
        else:
            self.settings['add_to_app_menu'] = self.add_to_app_menu_checkbox.isChecked()
        self.settings['theme'] = theme_map.get(self.theme_combo.currentIndex(), 'system')

        # Merge only the fields this dialog owns into the current settings.
        # Saving the dialog's startup snapshot would otherwise clobber newer
        # exclusions and the persisted window/splitter layout.
        managed_keys = (
            'restore_default_on_close',
            'prompt_on_close',
            'auto_detect_interval',
            'auto_apply_games',
            'multi_game_mode',
            'preferred_game_name',
            'minimize_to_tray',
            'start_minimized_to_tray',
            'start_at_login',
            'add_to_app_menu',
            'theme',
        )
        current_settings = self.config.load_settings()
        for key in managed_keys:
            if key in self.settings:
                current_settings[key] = self.settings[key]
        self.settings = current_settings
        self.config.save_settings(self.settings)
        errors = []
        icon_path = None
        need_icon = not self.config.is_flatpak() and (
            self.settings['start_at_login'] or self.settings['add_to_app_menu']
        )
        if need_icon:
            main_win = self.window()
            if hasattr(main_win, '_install_app_icon_to_hicolor'):
                icon_path = main_win._install_app_icon_to_hicolor()
        portal_pending = False
        if self.config.is_flatpak():
            self.config.disable_autostart()
            pair = (
                self.settings["start_at_login"],
                self.settings["start_minimized_to_tray"],
            )
            if pair != self._portal_login_snapshot:
                portal_pending = True

                def _on_portal_done(ok: bool, msg: str) -> None:
                    if ok:
                        self._portal_login_snapshot = pair
                        QMessageBox.information(
                            self,
                            "Settings saved",
                            "Settings saved.\n\n" + msg,
                        )
                    else:
                        self.start_at_login_checkbox.setChecked(self._portal_login_snapshot[0])
                        self.start_minimized_checkbox.setChecked(self._portal_login_snapshot[1])
                        self.settings["start_at_login"] = self._portal_login_snapshot[0]
                        self.settings["start_minimized_to_tray"] = self._portal_login_snapshot[1]
                        self.config.save_settings(self.settings)
                        QMessageBox.warning(self, "Login autostart", msg)
                    self.settings_changed.emit(self.settings)

                from steam_pipewire.utils.portal_background import request_flatpak_login_autostart

                parent = self.window()
                request_flatpak_login_autostart(
                    parent if parent is not None else self,
                    pair[0],
                    pair[1],
                    _on_portal_done,
                )
        elif self.settings['start_at_login']:
            ok, msg = self.config.enable_autostart(self._exec_path, icon_path)
            if not ok:
                errors.append(f"Start at login: {msg}")
        else:
            self.config.disable_autostart()
        if self.config.is_flatpak():
            self.config.disable_desktop_entry()
        elif self.settings['add_to_app_menu']:
            ok, msg = self.config.enable_desktop_entry(self._exec_path, icon_path)
            if not ok:
                errors.append(f"Application menu: {msg}")
        else:
            self.config.disable_desktop_entry()
        if not portal_pending:
            self.settings_changed.emit(self.settings)
            if errors:
                QMessageBox.warning(
                    self,
                    "Settings saved with errors",
                    "Settings saved, but some options could not be applied:\n\n" + "\n".join(errors)
                )
            else:
                QMessageBox.information(self, "Settings saved", "Settings saved successfully.")
        # Apply theme immediately
        theme_str = self.settings['theme'].upper()
        theme = Theme[theme_str] if theme_str in Theme.__members__ else Theme.SYSTEM
        ThemeManager.apply_theme(QApplication.instance(), theme)
    
    def _on_copy_to_local_bin(self):
        """Copy the running binary to ~/.local/bin (standalone binary only)."""
        if self.config.is_flatpak():
            _, msg = self.config.install_to_local_bin()
            QMessageBox.information(self, "Flatpak", msg)
            return
        ok, msg = self.config.install_to_local_bin()
        self.copy_bin_status.setText(msg if ok else f"Not installed: {msg}")
        if ok:
            QMessageBox.information(self, "Installed", f"{msg}\n\nYou can run the app with: steam-audio-isolator")
        else:
            QMessageBox.warning(self, "Copy to ~/.local/bin", msg)
    
    def get_settings(self):
        """Get current settings"""
        return self.settings


class MainWindow(QMainWindow):
    """Main application window"""

    def __init__(self, exec_path=None):
        super().__init__()
        self._exec_path = exec_path or ""
        self.setWindowTitle("Steam Audio Isolator")

        self.pipewire = PipeWireController()
        self.config = ConfigManager()
        self.sources = []
        self.selected_sources = set()
        # Sources the user unchecked during this session; cleared when the
        # source disappears so a rediscovered process is auto-routed again.
        self.temporary_exclusions = set()
        self._updating_sources_ui = False
        self.detector_thread = None  # Track detector thread to prevent concurrent runs
        self.source_detection_timeout = None  # Watchdog timer for detection
        self.last_sources_hash = None  # Track source changes for auto-detect
        self.auto_detect_timer = None  # Timer for auto-detect polling
        self.previously_detected_games = set()  # Track game sources for auto-apply
        self._startup_auto_apply_done = False  # One-shot apply when games exist on first scan
        self.routes_poll_timer = None
        self.route_update_thread = None
        self._routes_snapshot = None
        self._routes_manual_refresh = False
        self._content_splitter = None
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.timeout.connect(self._save_window_geometry)

        # Interactive hover popover (lives inside this window so it positions
        # reliably on Wayland and can be clicked).
        self._source_tooltip = SourceTooltip(self)
        self._tooltip_anchor = None
        self._tooltip_data = None
        self._tooltip_show_timer = QTimer(self)
        self._tooltip_show_timer.setSingleShot(True)
        self._tooltip_show_timer.timeout.connect(self._show_pending_tooltip)
        self._tooltip_hide_timer = QTimer(self)
        self._tooltip_hide_timer.setSingleShot(True)
        self._tooltip_hide_timer.timeout.connect(self._maybe_hide_tooltip)

        # Load settings (theme applied in main() before window creation)
        self.settings = self.config.load_settings()
        
        # System tray
        self.tray_icon = None
        self.is_closing = False
        
        # Set custom colored icon for window
        self.setWindowIcon(self.create_app_icon())

        self.init_ui()
        self.setup_system_tray()
        self._restore_window_geometry()
        self.detect_sources()
        self.start_auto_detect()
        self.start_routes_poll()

    def _center_on_work_area(self):
        """Multi-monitor: (100,100) is arbitrary global coords and often lands on the wrong display."""
        app = QGuiApplication.instance()
        if app is None:
            self.move(100, 100)
            return
        screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = app.primaryScreen()
        if screen is None:
            self.move(100, 100)
            return
        area = screen.availableGeometry()
        fg = self.frameGeometry()
        fg.moveCenter(area.center())
        self.move(fg.topLeft())

    def _resize_to_default(self):
        """Pick a moderate default that fits the current monitor."""
        app = QGuiApplication.instance()
        screen = QGuiApplication.screenAt(QCursor.pos()) if app else None
        if screen is None and app is not None:
            screen = app.primaryScreen()
        if screen is None:
            self.resize(900, 900)
            return
        area = screen.availableGeometry()
        width = min(max(900, int(area.width() * 0.55)), 1100)
        height = min(max(720, int(area.height() * 0.70)), 1000)
        # Leave breathing room around the window even on short displays.
        width = min(width, max(640, area.width() - 80))
        height = min(height, max(560, area.height() - 120))
        self.resize(width, height)

    def _clamp_restored_geometry(self):
        """Only shrink a restored window when it no longer fits the screen."""
        if self.isMaximized() or self.isFullScreen():
            return
        app = QGuiApplication.instance()
        screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None and app is not None:
            screen = app.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        max_width = max(640, area.width() - 80)
        max_height = max(560, area.height() - 120)
        if self.width() > max_width or self.height() > max_height:
            self.resize(min(self.width(), max_width), min(self.height(), max_height))
        if not area.contains(self.frameGeometry()):
            fg = self.frameGeometry()
            fg.moveCenter(area.center())
            self.move(fg.topLeft())

    def _restore_window_geometry(self):
        """Restore window size/position and splitter sizes, or pick a sane default."""
        self.setMinimumSize(520, 480)

        restored = False
        saved = self.settings.get('window_geometry')
        if saved:
            try:
                self.restoreGeometry(QByteArray.fromBase64(saved.encode('ascii')))
                restored = True
            except Exception:
                restored = False
        if restored:
            self._clamp_restored_geometry()
        else:
            self._resize_to_default()
            self._center_on_work_area()

        if self._content_splitter is not None:
            sizes = self.settings.get('routing_splitter_sizes')
            if isinstance(sizes, list) and len(sizes) == 2:
                try:
                    total = int(sizes[0]) + int(sizes[1])
                    # Ignore values captured while the window was hidden: the
                    # splitter has no real layout height yet and would come back
                    # cramped on the next launch.
                    if total >= int(self.height() * 0.5):
                        self._content_splitter.setSizes(
                            [max(1, int(sizes[0])), max(1, int(sizes[1]))]
                        )
                except Exception:
                    pass

        # Persist the initial/default geometry too (the window may start hidden
        # in the tray and never receive a user resize event).
        QTimer.singleShot(1000, self._save_window_geometry)

    def _schedule_layout_save(self, *args):
        """Debounce layout writes while the user resizes/moves the window."""
        timer = getattr(self, '_layout_save_timer', None)
        if timer is not None:
            timer.start(600)

    def _save_window_geometry(self):
        import logging
        try:
            geometry = bytes(self.saveGeometry().toBase64()).decode('ascii')
            self.config.set_setting('window_geometry', geometry)
            # Splitter sizes are only meaningful once the window has a real
            # layout (visible); avoid persisting hidden-layout minimums.
            if self._content_splitter is not None and self.isVisible():
                self.config.set_setting(
                    'routing_splitter_sizes', self._content_splitter.sizes()
                )
        except Exception as e:
            logging.getLogger(__name__).debug(f"Could not save window geometry: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._source_tooltip.hide()
        self._schedule_layout_save()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._schedule_layout_save()

    def init_ui(self):
        """Initialize the user interface"""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(8, 6, 8, 6)
        main_layout.setSpacing(6)

        # Header with title and info
        header_layout = QHBoxLayout()
        
        # Title on the left
        title = QLabel("Steam Audio Isolator")
        title_font = QFont()
        title_font.setPointSize(16)
        title_font.setBold(True)
        title.setFont(title_font)
        header_layout.addWidget(title)
        
        # Info note on the right - changes based on restore_default_on_close setting
        restore_on_close = self.settings.get('restore_default_on_close', True)
        minimize_to_tray = self.settings.get('minimize_to_tray', True)
        
        if minimize_to_tray:
            info_text = "Minimize to tray enabled. " + ("Quitting will restore default routing" if restore_on_close else "Quitting will keep current routing")
        else:
            info_text = "Closing will restore default routing" if restore_on_close else "Closing will keep current routing"
        
        self.info_note = QLabel(info_text)
        self.info_note.setStyleSheet("font-size: 10px; padding: 5px;")
        self.info_note.setWordWrap(True)
        self.info_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_layout.addWidget(self.info_note)
        
        main_layout.addLayout(header_layout)
        
        # Status label
        self.status_label = QLabel("Detecting audio sources...")
        self.status_label.setStyleSheet("font-size: 11px;")
        main_layout.addWidget(self.status_label)

        # Create tabs for different views
        self.tab_widget = QTabWidget()
        
        # Routing tab
        routing_tab = self.create_routing_tab()
        self.tab_widget.addTab(routing_tab, "Audio Routing")
        
        # Info tab
        info_tab = self.create_info_tab()
        self.tab_widget.addTab(info_tab, "System Info")
        
        # Settings tab
        self.settings_tab = SettingsDialog(self.config, exec_path=self._exec_path)
        self.settings_tab.settings_changed.connect(self.on_settings_changed)
        self.tab_widget.addTab(self.settings_tab, "Settings")
        
        # Profiles tab
        profiles_tab = self.create_profiles_tab()
        self.tab_widget.addTab(profiles_tab, "Profiles")
        
        # About tab
        about_tab = self.create_about_tab()
        self.tab_widget.addTab(about_tab, "About")
        
        main_layout.addWidget(self.tab_widget)
        central_widget.setLayout(main_layout)

    def setup_system_tray(self):
        """Setup system tray icon and menu"""
        import logging
        logger = logging.getLogger(__name__)
        
        # Some shells delay tray host registration (or keep it hidden at login).
        # Create the icon anyway so Qt can attach it when the host appears.
        if not QSystemTrayIcon.isSystemTrayAvailable():
            logger.warning("System tray host not available yet; initializing tray icon anyway")
        
        # Create custom colored icon
        icon = self.create_app_icon()
        
        # Create tray icon
        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setIcon(icon)
        self.tray_icon.setToolTip("Steam Audio Isolator")
        
        # Create tray menu
        tray_menu = QMenu()
        
        show_action = QAction("Show Window", self)
        show_action.triggered.connect(self.show_from_tray)
        tray_menu.addAction(show_action)
        
        settings_action = QAction("Settings…", self)
        settings_action.triggered.connect(self.show_settings_from_tray)
        tray_menu.addAction(settings_action)
        
        tray_menu.addSeparator()
        
        apply_action = QAction("Apply Routing", self)
        apply_action.triggered.connect(self.apply_routing)
        tray_menu.addAction(apply_action)
        
        clear_action = QAction("Clear Routes", self)
        clear_action.triggered.connect(self.clear_all_routes)
        tray_menu.addAction(clear_action)
        
        refresh_action = QAction("Refresh Sources", self)
        refresh_action.triggered.connect(self.detect_sources)
        tray_menu.addAction(refresh_action)
        
        tray_menu.addSeparator()
        
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit_application)
        tray_menu.addAction(quit_action)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self.tray_icon_activated)
        self.tray_icon.show()

        logger.debug("System tray icon initialized")

    def show_tray_launch_notification(self):
        """Show a short tray popup so the user notices the app is running in the tray."""
        if not self.tray_icon or not self.tray_icon.isVisible():
            return
        self.tray_icon.showMessage(
            "Steam Audio Isolator",
            "Running in the system tray. Click the tray icon to open, or right-click for menu.",
            QSystemTrayIcon.MessageIcon.Information,
            4000
        )

    @staticmethod
    def _format_game_names_line(names, max_shown=6):
        """Comma-separated list; truncates long lists for tray/status text."""
        if not names:
            return ""
        names = sorted(names)
        if len(names) <= max_shown:
            return ", ".join(names)
        head = ", ".join(names[:max_shown])
        return f"{head} (+{len(names) - max_shown} more)"

    def _notify_auto_routed_games(self, game_names, success, detail_message=""):
        """Tray balloon (if available) plus status line when auto-routing runs."""
        names = sorted(game_names) if game_names else []
        if success and names:
            if len(names) == 1:
                body = f"Routed «{names[0]}» to Steam recording."
            else:
                body = (
                    f"Routed {len(names)} games to Steam recording:\n"
                    f"{self._format_game_names_line(names)}"
                )
            if detail_message:
                body += f"\n{detail_message}"
            status = f"Routed to Steam: {self._format_game_names_line(names, max_shown=3)}"
        elif success:
            body = "Audio routing applied to Steam recording."
            if detail_message:
                body += f"\n{detail_message}"
            status = "Routed to Steam recording"
        else:
            line = self._format_game_names_line(names) if names else ""
            if line:
                body = f"Routing failed for: {line}"
                if detail_message:
                    body += f"\n{detail_message}"
            else:
                body = detail_message or "Could not route to Steam recording."
            status = f"✗ {body.splitlines()[0][:80]}"

        if self.tray_icon:
            self.tray_icon.showMessage(
                "Steam Audio Isolator",
                body[:512],
                QSystemTrayIcon.MessageIcon.Information if success else QSystemTrayIcon.MessageIcon.Warning,
                6000 if len(body) > 120 else 4500,
            )
        self.status_label.setText(status)
        self.status_label.setStyleSheet(
            "color: #4CAF50; font-size: 11px;"
            if success
            else "color: #f44336; font-size: 11px;"
        )
    
    def create_app_icon(self, size=64):
        """Create app icon: rounded square with source -> direct path -> target (distinct from Steam/generic audio)."""
        from PyQt6.QtGui import QLinearGradient, QPen, QBrush, QPolygon, QPainterPath
        from PyQt6.QtCore import QPoint, QRectF
        scale = size / 64.0
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        margin = 4 * scale
        rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
        gradient = QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0, QColor(0, 175, 175))
        gradient.setColorAt(1, QColor(0, 115, 155))
        painter.setBrush(QBrush(gradient))
        painter.setPen(QPen(QColor(0, 95, 125), max(1, int(2 * scale))))
        painter.drawRoundedRect(rect, 12 * scale, 12 * scale)

        sx, sy = 14 * scale, 36 * scale
        speaker_points = [
            QPoint(int(sx), int(sy + 10 * scale)),
            QPoint(int(sx + 12 * scale), int(sy + 6 * scale)),
            QPoint(int(sx + 12 * scale), int(sy + 18 * scale)),
            QPoint(int(sx), int(sy + 14 * scale)),
        ]
        painter.setBrush(QBrush(QColor(255, 255, 255, 230)))
        painter.setPen(QPen(QColor(0, 90, 120), max(1, int(1.2 * scale))))
        painter.drawPolygon(QPolygon(speaker_points))
        painter.drawRect(int(sx - 4 * scale), int(sy + 8 * scale), int(4 * scale), int(6 * scale))

        path = QPainterPath()
        path.moveTo(sx + 14 * scale, sy + 12 * scale)
        path.cubicTo(size * 0.5, size * 0.35, size * 0.65, size * 0.25, size - 14 * scale, 14 * scale)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255), max(2, int(3 * scale))))
        painter.drawPath(path)

        cx, cy = size - 14 * scale, 14 * scale
        r = 5 * scale
        painter.setBrush(QBrush(QColor(255, 255, 255)))
        painter.setPen(QPen(QColor(0, 90, 120), max(1, int(1.2 * scale))))
        painter.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))

        painter.end()
        return QIcon(pixmap)

    def _install_app_icon_to_hicolor(self):
        """Install app icon to ~/.local/share/icons/hicolor. Returns full path to 256px icon for desktop Icon=, or None."""
        import logging
        from pathlib import Path
        logger = logging.getLogger(__name__)
        base = xdg_data_home() / 'icons' / 'hicolor'
        aid = flatpak_app_id()
        name = f"{aid}.png" if aid else "steam-audio-isolator.png"
        icon_256_path = None
        for s in (48, 64, 128, 256):
            dir_path = base / f'{s}x{s}' / 'apps'
            dir_path.mkdir(parents=True, exist_ok=True)
            path = dir_path / name
            pixmap = self.create_app_icon(size=s).pixmap(s, s)
            if not pixmap.isNull() and pixmap.save(str(path), 'PNG'):
                logger.debug(f"Installed icon to {path}")
                if s == 256:
                    icon_256_path = str(path.resolve())
            else:
                logger.warning(f"Failed to save icon to {path}")
        return icon_256_path

    def tray_icon_activated(self, reason):
        """Handle tray icon activation"""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_visibility()
    
    def show_from_tray(self):
        """Show window from system tray"""
        self.show()
        # Wayland does not support requestActivate(); skip to avoid qt.qpa.wayland warning
        if QGuiApplication.platformName() != "wayland":
            self.activateWindow()
            self.raise_()

    def show_settings_from_tray(self):
        """Show window and switch to Settings tab (from tray)."""
        self.show_from_tray()
        self.tab_widget.setCurrentWidget(self.settings_tab)

    def toggle_visibility(self):
        """Toggle window visibility"""
        if self.isVisible():
            self.hide()
        else:
            self.show_from_tray()
    
    def quit_application(self):
        """Quit the application completely"""
        import logging
        logger = logging.getLogger(__name__)
        logger.info("Quitting application via tray menu")
        
        # Set flag to indicate we want to actually quit (not minimize)
        self.is_closing = True
        
        # closeEvent will handle the confirmation and cleanup
        self.close()

    def maybe_prompt_install_once(self):
        """One-time prompt to install binary to ~/.local/bin when not already there."""
        if self.config.is_flatpak():
            return
        if not self.config.is_frozen():
            return
        if self.config.get_setting('install_prompt_shown'):
            return
        if self.config.is_running_from_local_bin():
            return
        reply = QMessageBox.question(
            self,
            "Install to ~/.local/bin?",
            "Install Steam Audio Isolator to ~/.local/bin for easy access and reliable application menu/autostart?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        self.config.set_setting('install_prompt_shown', True)
        if reply == QMessageBox.StandardButton.Yes:
            ok, msg = self.config.install_to_local_bin()
            if ok:
                QMessageBox.information(
                    self,
                    "Installed",
                    f"{msg}\n\nYou can run the app with: steam-audio-isolator\nAdd to application menu in Settings if desired."
                )
            else:
                QMessageBox.warning(self, "Install", msg)

    def create_routing_tab(self) -> QWidget:
        """Create the audio routing configuration tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        # Instructions (dynamic based on auto-apply setting)
        self.routing_instructions = QLabel()
        self.routing_instructions.setTextFormat(Qt.TextFormat.RichText)
        self.routing_instructions.setWordWrap(True)
        # Keep layout styling but let colors come from the platform theme.
        self.routing_instructions.setStyleSheet(
            "padding: 4px 6px; font-size: 11px; border-left: 4px solid #ffc107; border-radius: 3px;"
        )
        self._update_routing_instructions()
        layout.addWidget(self.routing_instructions)

        # Source list area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.sources_scroll = scroll
        self.sources_group = QGroupBox("Available Audio Sources")
        self.sources_group.setToolTip(
            "Check sources to include in Steam recording.\n"
            "Unchecking a routed source disconnects it immediately and excludes it temporarily.\n"
            "Right-click for a permanent exclusion."
        )
        self.sources_layout = QVBoxLayout(self.sources_group)
        self.sources_layout.setContentsMargins(4, 4, 4, 4)
        self.sources_layout.setSpacing(2)
        scroll.setWidget(self.sources_group)
        scroll.setMinimumHeight(160)
        scroll.verticalScrollBar().valueChanged.connect(
            lambda: self._source_tooltip.hide()
        )

        # Control buttons
        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 2, 0, 2)
        button_layout.setSpacing(6)

        refresh_btn = QPushButton("🔄 Refresh Sources")
        refresh_btn.clicked.connect(self.detect_sources)
        button_layout.addWidget(refresh_btn)

        button_layout.addStretch()

        apply_btn = QPushButton("Apply Routing")
        apply_btn.clicked.connect(self.apply_routing)
        apply_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 5px; font-weight: bold;")
        apply_btn.setToolTip("Click to create audio connections for checked sources.\nThis is a manual action - routing is NOT automatic.")
        button_layout.addWidget(apply_btn)

        clear_btn = QPushButton("Clear All Routes")
        clear_btn.clicked.connect(self.clear_all_routes)
        button_layout.addWidget(clear_btn)

        layout.addLayout(button_layout)

        # Sources and current routes share a vertical splitter for better small-window behavior.
        routes_group = self.create_routes_tab()
        routes_group.setMinimumHeight(150)

        content_splitter = QSplitter(Qt.Orientation.Vertical)
        content_splitter.setChildrenCollapsible(False)
        content_splitter.addWidget(scroll)
        content_splitter.addWidget(routes_group)
        content_splitter.setStretchFactor(0, 3)
        content_splitter.setStretchFactor(1, 2)
        content_splitter.setSizes([600, 300])
        content_splitter.splitterMoved.connect(self._schedule_layout_save)
        self._content_splitter = content_splitter
        layout.addWidget(content_splitter, 1)

        widget.setLayout(layout)
        return widget

    def create_routes_tab(self) -> QWidget:
        """Create the current routes display section"""
        section = QGroupBox("Current Routes")
        section.setToolTip(
            "Direct links from sources → Steam game recording input. "
            "Checks automatically; the list only updates when routes change."
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)

        header = QHBoxLayout()
        self.routes_status_label = QLabel("—")
        self.routes_status_label.setStyleSheet("font-size: 11px;")
        header.addWidget(self.routes_status_label)
        header.addStretch()

        refresh_routes_btn = QPushButton("Refresh now")
        refresh_routes_btn.setToolTip("Routes also update automatically when they change.")
        refresh_routes_btn.clicked.connect(lambda: self.update_current_routes(manual=True))
        header.addWidget(refresh_routes_btn)
        layout.addLayout(header)

        self.routes_table = QTableWidget(0, 4)
        self.routes_table.setHorizontalHeaderLabels(
            ["Source", "Node ID", "Channel", "Link ID"]
        )
        self.routes_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for col in (1, 2, 3):
            self.routes_table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        self.routes_table.verticalHeader().setVisible(False)
        self.routes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.routes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.routes_table.setAlternatingRowColors(True)
        self.routes_table.setMinimumHeight(140)
        self.routes_table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout.addWidget(self.routes_table)

        return section

    def create_info_tab(self) -> QWidget:
        """Create the system information tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        layout.addWidget(QLabel("PipeWire System Information:"))

        self.info_text = QTextEdit()
        self.info_text.setReadOnly(True)
        self.info_text.setFont(QFont("Monospace"))
        layout.addWidget(self.info_text)

        update_info_btn = QPushButton("Update Info")
        update_info_btn.clicked.connect(self.update_system_info)
        layout.addWidget(update_info_btn)

        widget.setLayout(layout)
        return widget

    def create_profiles_tab(self) -> QWidget:
        """Create the profile management tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        # Save current selection as profile
        save_group = QGroupBox("Save Current Selection as Profile")
        save_layout = QHBoxLayout()
        save_layout.addWidget(QLabel("Profile name:"))
        self.profile_name_input = QLineEdit()
        self.profile_name_input.setPlaceholderText("e.g., Game Only, Game + Discord")
        save_layout.addWidget(self.profile_name_input)
        save_btn = QPushButton("Save Profile")
        save_btn.clicked.connect(self.save_profile)
        save_layout.addWidget(save_btn)
        save_group.setLayout(save_layout)
        layout.addWidget(save_group)

        # Load/Delete profiles
        list_group = QGroupBox("Saved Profiles")
        list_layout = QVBoxLayout()
        
        list_layout.addWidget(QLabel("Click to load a profile:"))
        
        self.profiles_list = QListWidget()
        self.profiles_list.itemClicked.connect(self.on_profile_selected)
        list_layout.addWidget(self.profiles_list)
        
        button_layout = QHBoxLayout()
        load_btn = QPushButton("Load Selected")
        load_btn.clicked.connect(self.load_selected_profile)
        button_layout.addWidget(load_btn)
        
        delete_btn = QPushButton("Delete Selected")
        delete_btn.setStyleSheet("background-color: #f44336; color: white;")
        delete_btn.clicked.connect(self.delete_selected_profile)
        button_layout.addWidget(delete_btn)
        
        refresh_btn = QPushButton("🔄 Refresh List")
        refresh_btn.clicked.connect(self.refresh_profiles_list)
        button_layout.addWidget(refresh_btn)
        
        list_layout.addLayout(button_layout)
        list_group.setLayout(list_layout)
        layout.addWidget(list_group)
        
        widget.setLayout(layout)
        
        # Load initial profile list
        self.refresh_profiles_list()
        
        return widget

    def create_about_tab(self) -> QWidget:
        """Create the About/Help tab"""
        widget = QWidget()
        layout = QVBoxLayout()
        layout.setSpacing(20)
        
        # Title
        title = QLabel("Steam Audio Isolator")
        title_font = QFont()
        title_font.setPointSize(18)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        
        # Subtitle
        subtitle = QLabel("Isolate game audio for clean Steam game recording")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("font-size: 12px; margin-bottom: 10px;")
        layout.addWidget(subtitle)
        
        # Updates: in-app GitHub check + download only for standalone frozen binary; Flatpak uses system updater
        try:
            from steam_pipewire.utils import updater
            if updater.is_flatpak():
                fp_updates = QLabel(
                    "<b>Updates</b><br>This Flatpak is updated with your software center or "
                    "<code>flatpak update</code> — no in-app update check."
                )
                fp_updates.setWordWrap(True)
                layout.addWidget(fp_updates)
            elif updater.is_frozen():
                update_group = QGroupBox("Updates")
                update_layout = QVBoxLayout()
                update_status = QLabel(
                    "Click Check for updates to compare this build to the latest release on GitHub."
                )
                update_status.setWordWrap(True)
                update_layout.addWidget(update_status)
                btn_row = QHBoxLayout()
                check_btn = QPushButton("Check for updates")
                download_btn = QPushButton("Download update")
                restart_btn = QPushButton("Restart to apply update")
                btn_row.addWidget(check_btn)
                btn_row.addWidget(download_btn)
                btn_row.addWidget(restart_btn)
                btn_row.addStretch()
                download_btn.setVisible(False)
                restart_btn.setVisible(updater.has_pending_update())
                update_layout.addLayout(btn_row)
                update_group.setLayout(update_layout)
                layout.addWidget(update_group)
                widget.update_status_label = update_status
                widget.update_download_btn = download_btn
                widget.update_restart_btn = restart_btn
                widget.update_download_url = None
                check_thread = [None]
                download_thread = [None]

                def on_check_result(success, message, latest_tag, download_url, release_page_url):
                    update_status.setText(message)
                    widget.update_download_url = download_url
                    if download_url:
                        download_btn.setVisible(True)
                        restart_btn.setVisible(False)
                    else:
                        download_btn.setVisible(False)
                        restart_btn.setVisible(updater.has_pending_update())

                def on_check_clicked():
                    check_btn.setEnabled(False)
                    update_status.setText("Checking...")
                    t = UpdateCheckThread()
                    check_thread[0] = t
                    t.result.connect(on_check_result)
                    t.finished.connect(lambda: check_btn.setEnabled(True))
                    t.start()

                def on_download_result(success, message):
                    update_status.setText(message)
                    if success:
                        download_btn.setVisible(False)
                        restart_btn.setVisible(True)

                def on_download_clicked():
                    url = getattr(widget, "update_download_url", None)
                    if not url:
                        return
                    download_btn.setEnabled(False)
                    update_status.setText("Downloading...")
                    t = DownloadUpdateThread(url)
                    download_thread[0] = t
                    t.result.connect(on_download_result)
                    t.finished.connect(lambda: download_btn.setEnabled(True))
                    t.start()

                def on_restart_clicked():
                    ok, msg = updater.restart_to_apply()
                    if not ok:
                        update_status.setText(msg or "Restart failed. Try closing and running the app again.")

                check_btn.clicked.connect(on_check_clicked)
                download_btn.clicked.connect(on_download_clicked)
                restart_btn.clicked.connect(on_restart_clicked)
        except Exception:
            pass

        # Main description
        description = QLabel(
            "<h3>What This App Does</h3>"
            "<p>Steam's game recording feature on Linux captures <b>all audio</b> by default - "
            "including system notifications, browser audio, and background applications. "
            "This makes your recordings cluttered with unwanted sounds.</p>"
            
            "<p><b>Steam Audio Isolator</b> solves this problem by creating direct audio connections "
            "from your game to Steam's recording input, bypassing the system audio mixer entirely.</p>"
            
            "<h3>How It Works</h3>"
            "<p><b>Without this app:</b><br>"
            "Game → Audio Sink (speakers) → Steam Recording<br>"
            "<i>Steam records everything going to your speakers</i></p>"
            
            "<p><b>With this app:</b><br>"
            "Game → Direct Connection → Steam Recording<br>"
            "Other Audio → Audio Sink → Speakers (not recorded)<br>"
            "<i>Steam only records what you select</i></p>"
            
            "<h3>Quick Start</h3>"
            "<ol>"
            "<li><b>Audio Routing Tab:</b> Check the games you want to record</li>"
            "<li>Click <b>Apply Routing</b> to create direct connections</li>"
            "<li><b>Current Routes Section:</b> Table of active links to Steam (auto-refreshed)</li>"
            "<li><b>Profiles Tab:</b> Save/load routing configurations</li>"
            "<li><b>Settings Tab:</b> Configure behavior and preferences</li>"
            "</ol>"
            
            "<h3>Technology</h3>"
            "<p>Uses <b>PipeWire</b> audio system to route audio streams directly between "
            "applications without going through the system mixer. This provides clean, "
            "isolated game audio for your Steam recordings.</p>"
            
            f"<p style='margin-top: 20px; color: #666; font-size: 10px;'>"
            f"Version {__import__('steam_pipewire').__version__} | "
            f"Build {getattr(__import__('steam_pipewire'), '__build_timestamp__', 'unknown')} | "
            f"Config: {self.config.config_dir} | "
            f"Logs: {app_cache_dir('steam-audio-isolator') / 'steam-audio-isolator.log'}"
            "</p>"
        )
        description.setWordWrap(True)
        description.setTextFormat(Qt.TextFormat.RichText)
        description.setOpenExternalLinks(True)
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(description)
        layout.addWidget(scroll)
        
        widget.setLayout(layout)
        return widget

    def on_profile_selected(self, item):
        """Handle profile selection in list"""
        # This just marks the item as selected for load/delete operations
        pass

    def save_profile(self):
        """Save current source selection as a profile"""
        import logging
        logger = logging.getLogger(__name__)
        
        profile_name = self.profile_name_input.text().strip()
        if not profile_name:
            QMessageBox.warning(self, "Error", "Please enter a profile name")
            return
        
        # Create profile data
        profile_data = {
            "name": profile_name,
            "sources": list(self.selected_sources),
            "timestamp": __import__('time').strftime("%Y-%m-%d %H:%M:%S")
        }
        
        try:
            self.config.save_profile(profile_name, profile_data)
            logger.info(f"Profile saved: {profile_name}")
            QMessageBox.information(self, "Success", f"Profile '{profile_name}' saved!")
            self.profile_name_input.clear()
            self.refresh_profiles_list()
        except Exception as e:
            logger.error(f"Error saving profile: {e}")
            QMessageBox.critical(self, "Error", f"Failed to save profile: {e}")

    def load_selected_profile(self):
        """Load the selected profile"""
        import logging
        logger = logging.getLogger(__name__)
        
        current_item = self.profiles_list.currentItem()
        if not current_item:
            QMessageBox.warning(self, "Error", "Please select a profile to load")
            return
        
        profile_name = current_item.text()
        
        try:
            profile_data = self.config.load_profile(profile_name)
            sources_to_select = profile_data.get("sources", [])
            
            # Update selected sources
            self.selected_sources = set(sources_to_select)
            # An explicit profile load overrides sticky exclusions for its sources.
            for name in sources_to_select:
                self.temporary_exclusions.discard(canonical_source_name(name))
                self.config.remove_excluded_source(name)
            logger.info(f"Profile loaded: {profile_name}")
            logger.debug(f"Selected sources: {self.selected_sources}")
            
            # Update UI
            self.update_sources_list()
            
            # Automatically apply routing
            self.apply_routing()
            
            QMessageBox.information(self, "Success", f"Profile '{profile_name}' loaded and routing applied!\n\nSelected sources:\n" + "\n".join(sources_to_select))
        except Exception as e:
            logger.error(f"Error loading profile: {e}")
            QMessageBox.critical(self, "Error", f"Failed to load profile: {e}")

    def delete_selected_profile(self):
        """Delete the selected profile"""
        import logging
        logger = logging.getLogger(__name__)
        
        current_item = self.profiles_list.currentItem()
        if not current_item:
            QMessageBox.warning(self, "Error", "Please select a profile to delete")
            return
        
        profile_name = current_item.text()
        
        reply = QMessageBox.question(
            self, "Confirm Delete",
            f"Are you sure you want to delete profile '{profile_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.config.delete_profile(profile_name)
                logger.info(f"Profile deleted: {profile_name}")
                QMessageBox.information(self, "Success", f"Profile '{profile_name}' deleted!")
                self.refresh_profiles_list()
            except Exception as e:
                logger.error(f"Error deleting profile: {e}")
                QMessageBox.critical(self, "Error", f"Failed to delete profile: {e}")

    def refresh_profiles_list(self):
        """Refresh the list of saved profiles"""
        self.profiles_list.clear()
        profiles = self.config.list_profiles()
        
        if profiles:
            for profile_name in sorted(profiles):
                item = QListWidgetItem(profile_name)
                self.profiles_list.addItem(item)
        else:
            item = QListWidgetItem("No profiles saved yet")
            item.setForeground(QBrush(QColor("gray")))
            self.profiles_list.addItem(item)

    def detect_sources(self):
        """Detect audio sources in background"""
        import logging
        logger = logging.getLogger(__name__)
        
        # Prevent concurrent detection runs
        if self.detector_thread and self.detector_thread.isRunning():
            logger.debug("Source detection already in progress, skipping...")
            return
        
        logger.debug("Starting source detection thread...")
        
        # Each thread gets its own detector instance to avoid concurrency issues
        self.detector_thread = SourceDetectorThread(SourceDetector())
        self.detector_thread.sources_found.connect(self.on_sources_detected)
        self.detector_thread.error_occurred.connect(self.on_detection_error)
        self.detector_thread.start()
        
        # Set a watchdog timer - if detection takes > 5 seconds, force timeout
        self.source_detection_timeout = QTimer()
        self.source_detection_timeout.setSingleShot(True)
        self.source_detection_timeout.timeout.connect(self._on_detection_timeout)
        self.source_detection_timeout.start(5000)  # 5 second timeout
    
    def _on_detection_timeout(self):
        """Handle source detection timeout"""
        import logging
        logger = logging.getLogger(__name__)
        
        if self.detector_thread and self.detector_thread.isRunning():
            logger.error("Source detection timeout; killing pw-dump subprocess (avoid QThread.terminate)")
            try:
                self.detector_thread.detector.abort_active_dump()
            except Exception:
                pass
            self.status_label.setText("✗ Source detection timed out (PipeWire issue)")
            self.status_label.setStyleSheet("font-size: 11px;")
    
    def start_auto_detect(self):
        """Start automatic source detection polling with configurable interval"""
        import logging
        logger = logging.getLogger(__name__)
        
        interval_ms = self.settings.get('auto_detect_interval', 3) * 1000
        
        self.auto_detect_timer = QTimer()
        self.auto_detect_timer.timeout.connect(self._check_for_source_changes)
        self.auto_detect_timer.start(int(interval_ms))
        logger.debug(f"Auto-detect polling started ({interval_ms/1000}s interval)")

    def start_routes_poll(self):
        """Periodically refresh PipeWire→Steam links (same interval as source auto-detect)."""
        import logging
        logger = logging.getLogger(__name__)
        interval_ms = max(1, self.settings.get('auto_detect_interval', 3)) * 1000
        if self.routes_poll_timer:
            self.routes_poll_timer.stop()
        self.routes_poll_timer = QTimer(self)
        self.routes_poll_timer.timeout.connect(self.update_current_routes)
        self.routes_poll_timer.start(int(interval_ms))
        logger.debug(f"Routes poll started ({interval_ms/1000}s)")
        self.update_current_routes()
    
    def _check_for_source_changes(self):
        """Periodically check if sources have changed"""
        import logging
        import hashlib
        logger = logging.getLogger(__name__)
        
        # Skip if detection already running
        if self.detector_thread and self.detector_thread.isRunning():
            return
        
        # Get current sources (use cached detector)
        detector = SourceDetector()
        current_sources = detector.get_audio_sources()
        
        # Create hash of source list to detect changes
        sources_str = str(sorted([(s['id'], s['name']) for s in current_sources]))
        current_hash = hashlib.md5(sources_str.encode()).hexdigest()
        
        # If sources changed, trigger full update
        if current_hash != self.last_sources_hash:
            logger.debug(f"Source change detected! Old: {self.last_sources_hash}, New: {current_hash}")
            self.last_sources_hash = current_hash
            self.sources = current_sources
            
            # Check for new game sources
            excluded_sources = {
                canonical_source_name(name)
                for name in set(self.config.get_excluded_sources()) | self.temporary_exclusions
            }
            auto_apply_enabled = self.settings.get('auto_apply_games', True)
            
            current_games = {s['name'] for s in current_sources if s['type'] == 'Game'}
            new_games = {
                name for name in current_games - self.previously_detected_games
                if canonical_source_name(name) not in excluded_sources
            }
            
            if new_games and auto_apply_enabled:
                logger.info(f"New game(s) detected: {new_games}")
                # Update source list first
                self.update_sources_list()
                # Then auto-apply routing
                self._auto_apply_new_games(new_games)
            else:
                # Just update the source list
                self.update_sources_list()
            
            # Update tracked games
            self.previously_detected_games = current_games
            
            # Update status (auto-apply sets its own message + tray)
            if current_sources:
                if not (new_games and auto_apply_enabled):
                    self.status_label.setText(f"Found {len(current_sources)} audio source(s)")
                    self.status_label.setStyleSheet("font-size: 11px;")

    def _auto_apply_new_games(self, new_game_names=None):
        """Automatically apply routing when new games are detected.

        new_game_names: display names of games that triggered auto-apply (for notifications).
        If None, names are inferred from selected Game sources.
        """
        import logging
        logger = logging.getLogger(__name__)

        def _names_for_feedback():
            if new_game_names:
                return set(new_game_names) & self.selected_sources
            return {
                s['name']
                for s in self.sources
                if s.get('type') == 'Game' and s['name'] in self.selected_sources
            }
        
        if not self.selected_sources:
            logger.debug("No game sources selected, skipping auto-apply")
            return
        
        try:
            self.pipewire._update_steam_node()
            steam_node_id = self.pipewire.steam_node_id
            if not steam_node_id:
                logger.warning("Steam node not found, cannot auto-apply routing")
                self._notify_auto_routed_games(
                    _names_for_feedback(),
                    False,
                    "Steam recording input not found (is Steam running with Game Recording on?)",
                )
                return
            
            selected_source_ids, routed_game_names, routing_note = self._resolve_selected_sources_for_routing()
            
            if selected_source_ids:
                feedback_names = _names_for_feedback()
                if routed_game_names:
                    feedback_names = set(routed_game_names)
                if not feedback_names:
                    feedback_names = {
                        s['name']
                        for s in self.sources
                        if s['name'] in self.selected_sources
                    }

                logger.info(f"Auto-applying routing for: {self.selected_sources}")
                success, message = self.pipewire.create_audio_routing(selected_source_ids, steam_node_id)
                
                if success:
                    logger.info(f"Auto-apply successful: {message}")
                    self._notify_auto_routed_games(feedback_names, True, routing_note)
                    
                    # Update routes display
                    self.route_check_timer = QTimer()
                    self.route_check_timer.setSingleShot(True)
                    self.route_check_timer.timeout.connect(self.update_current_routes)
                    self.route_check_timer.start(500)
                else:
                    logger.warning(f"Auto-apply failed: {message}")
                    self._notify_auto_routed_games(feedback_names, False, message)
        except Exception as e:
            logger.error(f"Error in auto-apply: {e}")
            self._notify_auto_routed_games(
                _names_for_feedback() if self.selected_sources else set(),
                False,
                str(e),
            )

    
    def closeEvent(self, event):
        """Handle window close - optionally minimize to tray or quit"""
        import logging
        import time
        logger = logging.getLogger(__name__)

        # Persist layout even when this close only minimizes to the tray.
        self._save_window_geometry()
        
        # Check if we should minimize to tray instead of closing
        minimize_to_tray = self.settings.get('minimize_to_tray', True)
        restore_on_close = self.settings.get('restore_default_on_close', True)
        prompt_on_close = self.settings.get('prompt_on_close', True)
        
        # If trying to close via window X button and tray is enabled, minimize instead
        if not self.is_closing and minimize_to_tray and self.tray_icon:
            # Minimizing to tray — show popup so user sees it's in the tray
            logger.debug("Minimizing to system tray")
            self.hide()
            event.ignore()
            restore_msg = "Routes will be restored to default when you quit." if restore_on_close else "Current routes will be kept when you quit."
            if self.tray_icon.isVisible():
                self.tray_icon.showMessage(
                    "Steam Audio Isolator",
                    f"Minimized to system tray.\n{restore_msg}\nClick tray icon to open; right-click to quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000
                )
            return
        
        # Actually closing the application - show confirmation if enabled
        if prompt_on_close and (not hasattr(self, '_quit_confirmed') or not self._quit_confirmed):
            # Build confirmation message based on settings
            if restore_on_close:
                message = (
                    "Closing will restore default audio sink routing.\n"
                    "All game audio will disconnect from Steam and reconnect to speakers.\n\n"
                    "Do you want to close the application?"
                )
            else:
                message = (
                    "Current audio routing will remain active after closing.\n"
                    "Game audio will stay connected to Steam recording.\n\n"
                    "Do you want to close the application?"
                )
            
            reply = QMessageBox.question(
                self, "Confirm Close",
                message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            
            if reply == QMessageBox.StandardButton.No:
                self.is_closing = False  # Reset flag
                event.ignore()
                return
            
            self._quit_confirmed = True
        
        # Actually closing the application
        logger.debug("Application closing")
        
        # Hide tray icon
        if self.tray_icon:
            self.tray_icon.hide()
        
        # Stop auto-detect timer
        if self.auto_detect_timer:
            self.auto_detect_timer.stop()
        if self.routes_poll_timer:
            self.routes_poll_timer.stop()
        
        # Check if restore on close is enabled
        if restore_on_close:
            logger.debug("App closing - restoring default sink routing...")
            
            # First, disconnect all direct game audio routes
            logger.debug("Disconnecting game audio routes...")
            success, message = self.pipewire.disconnect_all_from_steam()
            logger.debug(f"Disconnect result: {message}")
            
            # Small delay for PipeWire to process disconnections
            time.sleep(0.3)
            
            # Then reconnect the sink to restore default behavior
            logger.debug("Reconnecting audio sink...")
            success, message = self.pipewire.reconnect_sink_to_steam()
            if success:
                logger.info(f"Sink reconnected on close: {message}")
            else:
                logger.warning(f"Failed to reconnect sink on close: {message}")
            
            # Small delay to ensure PipeWire processes the connection
            time.sleep(0.5)
        else:
            logger.debug("App closing (restore on close disabled)")
        
        event.accept()

    def on_sources_detected(self, sources):
        """Handle detected sources"""
        # Cancel the watchdog timeout since detection completed
        if self.source_detection_timeout:
            self.source_detection_timeout.stop()
        
        self.sources = sources
        self.update_sources_list()

        import hashlib
        self.last_sources_hash = hashlib.md5(
            str(sorted([(s['id'], s['name']) for s in sources])).encode()
        ).hexdigest()
        self.previously_detected_games = {
            s['name'] for s in sources if s.get('type') == 'Game'
        }

        if not sources:
            self.status_label.setText("⚠ No audio sources detected (is PipeWire running?)")
            self.status_label.setStyleSheet("font-size: 11px;")
        else:
            self.status_label.setText(f"Found {len(sources)} audio source(s)")
            self.status_label.setStyleSheet("font-size: 11px;")

        # Games already running when the first scan finishes: auto-apply once (timer may not fire a "change")
        if not self._startup_auto_apply_done and any(
            s.get('type') == 'Game' for s in sources
        ):
            self._startup_auto_apply_done = True
            if self.settings.get('auto_apply_games', True):
                self.pipewire._update_steam_node()
                if self.pipewire.steam_node_id and self.selected_sources:
                    excluded = {
                        canonical_source_name(name)
                        for name in (
                            set(self.config.get_excluded_sources())
                            | self.temporary_exclusions
                        )
                    }
                    startup_games = {
                        s['name']
                        for s in sources
                        if s.get('type') == 'Game'
                        and canonical_source_name(s['name']) not in excluded
                    }
                    self._auto_apply_new_games(
                        startup_games if startup_games else None
                    )

    def on_detection_error(self, error):
        """Handle detection error"""
        if self.source_detection_timeout:
            self.source_detection_timeout.stop()
        self.status_label.setText(f"✗ Error detecting sources: {error}")
        self.status_label.setStyleSheet("font-size: 11px;")

    def update_sources_list(self):
        """Update the UI with detected sources - optimized for speed."""
        self._updating_sources_ui = True
        try:
            self._update_sources_list()
        finally:
            self._updating_sources_ui = False

    def _update_sources_list(self):
        import logging
        logger = logging.getLogger(__name__)
        
        # Block signals temporarily to avoid signal spam during update
        self.sources_group.blockSignals(True)
        
        # Clear existing widgets more efficiently
        while self.sources_layout.count():
            item = self.sources_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.sources:
            # No sources at all: temporary exclusions have nothing left to hold
            # on to, so clear them (a rediscovered process should auto-route).
            self.temporary_exclusions.clear()
            no_sources_label = QLabel("No audio sources detected")
            no_sources_label.setStyleSheet("")
            self.sources_layout.addWidget(no_sources_label)
            self.sources_group.blockSignals(False)
            return

        # Temporary exclusions live only as long as the source is visible.
        current_names = {canonical_source_name(s['name']) for s in self.sources}
        self.temporary_exclusions &= current_names

        # Get exclusions from config + this session
        permanent_exclusions = {
            canonical_source_name(name) for name in self.config.get_excluded_sources()
        }
        excluded_sources = permanent_exclusions | self.temporary_exclusions
        
        # Add checkboxes for each source, grouped by type
        type_groups = {}
        for source in self.sources:
            source_type = source['type']
            if source_type not in type_groups:
                type_groups[source_type] = []
            type_groups[source_type].append(source)

        # Display sources with compact type headers instead of nested group boxes.
        for source_type in sorted(type_groups.keys()):
            header = QLabel(f"<b>{source_type} sources</b>")
            header.setStyleSheet("margin-top: 6px;")
            self.sources_layout.addWidget(header)

            for source in type_groups[source_type]:
                # Create horizontal layout for checkbox + best estimate label
                row_layout = QHBoxLayout()
                row_layout.setContentsMargins(4, 0, 4, 0)
                row_layout.setSpacing(4)
                
                name = source['name']
                exclusion_key = canonical_source_name(name)
                status_text = ""
                status_tip = ""
                if exclusion_key in permanent_exclusions:
                    status_text = "excluded"
                    status_tip = "Permanently excluded from auto-routing"
                elif exclusion_key in self.temporary_exclusions:
                    status_text = "excluded (temp)"
                    status_tip = "Excluded until this source/process is rediscovered"
                checkbox = ElidedCheckBox(name)
                app_name = source.get('app_name', 'Unknown')
                
                # Set initial state without firing user-toggle handling.
                checkbox.blockSignals(True)
                if exclusion_key in excluded_sources:
                    checkbox.setChecked(False)
                    self.selected_sources.discard(name)
                elif source_type == 'Game':
                    # Auto-select games unless the user opted this source out.
                    checkbox.setChecked(True)
                    self.selected_sources.add(name)
                    logger.debug(f"Auto-selected game: {name}")
                elif source_type == 'System':
                    # System sources are never auto-selected - user must manually choose
                    checkbox.setChecked(False)
                    self.selected_sources.discard(name)
                else:
                    checkbox.setChecked(name in self.selected_sources)
                checkbox.blockSignals(False)
                
                # Full name + exclusion + (for system sources) a collapsible
                # warning are shown in the interactive hover popover instead of
                # a native tooltip, so the warning can be expanded on click.
                tooltip_data = {
                    "name": name,
                    "app_name": app_name,
                    "status_text": status_text,
                    "status_tip": status_tip,
                    "is_system": source_type == 'System',
                }
                checkbox.setToolTip("")  # replaced by the interactive popover
                checkbox.hovered.connect(
                    lambda cb=checkbox, d=tooltip_data: self._schedule_tooltip(cb, d)
                )
                checkbox.unhovered.connect(self._cancel_tooltip)

                # Connect state change handler
                checkbox.stateChanged.connect(
                    lambda state, s=source: self.on_source_toggled(s, state)
                )
                
                # Add context menu for exclusion
                checkbox.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                checkbox.customContextMenuRequested.connect(
                    lambda pos, s=source, cb=checkbox: self.show_source_context_menu(s, cb, pos)
                )
                
                row_layout.addWidget(checkbox, 1)
                
                # Add best estimate label if available (only for games)
                stream_purpose = source.get('stream_purpose', '')
                if stream_purpose and source_type == 'Game':
                    estimate_label = QLabel(f"(guess: {stream_purpose})")
                    estimate_label.setStyleSheet("font-size: 10px;")
                    estimate_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    estimate_label.setToolTip("Estimated based on audio buffer size - may be incorrect")
                    row_layout.addWidget(estimate_label, 0)

                # Keep exclusion state right-aligned so eliding the name never hides it.
                if status_text:
                    status_label = QLabel(status_text)
                    status_label.setStyleSheet("font-size: 10px; color: #d9534f;")
                    status_label.setAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                    status_label.setToolTip(status_tip)
                    row_layout.addWidget(status_label, 0)
                
                row_widget = QWidget()
                row_widget.setLayout(row_layout)
                self.sources_layout.addWidget(row_widget)

        self.sources_layout.addStretch()
        self.sources_group.blockSignals(False)

    # --- Interactive hover popover for source rows -------------------------

    def _schedule_tooltip(self, widget, data):
        """Show the source popover shortly after the mouse enters a row."""
        self._tooltip_anchor = widget
        self._tooltip_data = data
        self._tooltip_hide_timer.stop()
        self._tooltip_show_timer.start(350)

    def _cancel_tooltip(self):
        """Mouse left a row; hide the popover unless it moved onto the popover."""
        self._tooltip_show_timer.stop()
        self._schedule_tooltip_hide()

    def _schedule_tooltip_hide(self):
        self._tooltip_hide_timer.start(250)

    def _cancel_tooltip_hide(self):
        self._tooltip_hide_timer.stop()

    def _show_pending_tooltip(self):
        if self._tooltip_anchor is None or self._tooltip_data is None:
            return
        if not self._tooltip_anchor.isVisible() or not self._tooltip_anchor.underMouse():
            return
        self._source_tooltip.show_for(
            self._tooltip_data, self._tooltip_anchor, self
        )

    def _maybe_hide_tooltip(self):
        tip = self._source_tooltip
        if tip.isVisible() and (
            tip.underMouse()
            or (self._tooltip_anchor is not None and self._tooltip_anchor.underMouse())
        ):
            return
        tip.hide()

    def _position_tooltip_for(self, tip, anchor):
        """Move the popover (child of this window) just below the anchor,
        clamped to stay inside the main window."""
        global_pos = anchor.mapToGlobal(anchor.rect().bottomLeft())
        local = self.mapFromGlobal(global_pos)
        x = local.x()
        y = local.y() + 4
        mw_rect = self.rect()
        if x + tip.width() > mw_rect.width():
            x = max(0, mw_rect.width() - tip.width())
        if y + tip.height() > mw_rect.height():
            above = (
                self.mapFromGlobal(anchor.mapToGlobal(anchor.rect().topLeft())).y()
                - tip.height()
                - 4
            )
            y = above if above >= 0 else max(0, mw_rect.height() - tip.height())
        tip.move(max(0, x), max(0, y))

    def _reposition_tooltip(self):
        if self._tooltip_anchor is not None and self._source_tooltip.isVisible():
            self._position_tooltip_for(self._source_tooltip, self._tooltip_anchor)

    def show_source_context_menu(self, source, checkbox, pos):
        """Show context menu for source exclusions."""
        from PyQt6.QtWidgets import QMenu

        self._source_tooltip.hide()
        name = source['name']
        exclusion_key = canonical_source_name(name)
        permanent = exclusion_key in {
            canonical_source_name(n) for n in self.config.get_excluded_sources()
        }
        temporary = exclusion_key in self.temporary_exclusions

        menu = QMenu()
        if permanent or temporary:
            action = menu.addAction(f"Include «{name}» in auto-select")
            action.triggered.connect(lambda: self._include_source(source))
        else:
            permanent_action = menu.addAction(f"Exclude «{name}» permanently")
            permanent_action.triggered.connect(
                lambda: self._exclude_source(source, "permanent")
            )
            temporary_action = menu.addAction(f"Exclude «{name}» until rediscovered")
            temporary_action.triggered.connect(
                lambda: self._exclude_source(source, "temporary")
            )

        # exec() (not popup()) keeps the menu alive; a local QMenu passed to
        # popup() is garbage-collected immediately in PyQt6 and never shows.
        menu.exec(checkbox.mapToGlobal(pos))

    def _clear_source_exclusion(self, source) -> None:
        """Remove both permanent and temporary exclusions for a source."""
        name = source['name']
        exclusion_key = canonical_source_name(name)
        self.temporary_exclusions.discard(exclusion_key)
        self.config.remove_excluded_source(exclusion_key)
        self.selected_sources.add(name)

    def _include_source(self, source) -> None:
        """Context-menu action: undo an exclusion and refresh the list."""
        self._clear_source_exclusion(source)
        self.update_sources_list()

    def _remove_source_routes(self, source) -> None:
        """Disconnect a source from Steam immediately when it is excluded."""
        import logging
        logger = logging.getLogger(__name__)
        try:
            self.pipewire._update_steam_node()
            if not self.pipewire.steam_node_id:
                return
            ok, message = self.pipewire.disconnect_source_from_steam(source['id'])
            logger.info(f"Unroute «{source['name']}»: {message}")
            if ok and message != "Source is not connected to Steam":
                self.route_check_timer = QTimer()
                self.route_check_timer.setSingleShot(True)
                self.route_check_timer.timeout.connect(self.update_current_routes)
                self.route_check_timer.start(300)
        except Exception as e:
            logger.error(f"Failed to disconnect «{source.get('name')}» from Steam: {e}")

    def _exclude_source(self, source, mode: str = "permanent") -> None:
        """Stickily exclude a source and disconnect it from Steam right away.

        ``mode='permanent'`` persists in settings. ``mode='temporary'`` lasts
        until the source disappears from detection, so a rediscovered process
        is auto-routed again.
        """
        import logging
        logger = logging.getLogger(__name__)

        name = source['name']
        exclusion_key = canonical_source_name(name)
        mode = (mode or "permanent").lower()
        if mode == "temporary":
            self.temporary_exclusions.add(exclusion_key)
        else:
            self.config.add_excluded_source(exclusion_key)
            self.temporary_exclusions.discard(exclusion_key)

        self.selected_sources.discard(name)
        self._remove_source_routes(source)

        label = "until rediscovered" if mode == "temporary" else "permanently"
        self.status_label.setText(f"Excluded «{name}» {label}")
        self.status_label.setStyleSheet("font-size: 11px;")
        logger.info(f"Excluded source «{name}» ({mode})")

        # Refresh labels/tooltips and make sure the checkbox stays unchecked.
        self.update_sources_list()

    def on_source_toggled(self, source, state):
        """Handle a user (not programmatic) source checkbox change."""
        if self._updating_sources_ui:
            return
        self._source_tooltip.hide()

        if state == Qt.CheckState.Checked.value:
            self._clear_source_exclusion(source)
            self.update_sources_list()
            self.status_label.setText(
                f"Included «{source['name']}» — press Apply Routing to connect"
            )
            self.status_label.setStyleSheet("font-size: 11px;")
        else:
            # Plain uncheck = temporary exclusion. Permanent exclusion is an
            # explicit right-click action.
            self._exclude_source(source, "temporary")

    @staticmethod
    def _source_pid(source):
        """Best-effort process id for stable newest-game selection."""
        props = source.get('props', {})
        try:
            return int(props.get('application.process.id', 0))
        except (TypeError, ValueError):
            return 0

    def _resolve_selected_sources_for_routing(self):
        """Return source ids to route, routed game names, and a status note."""
        selected_entries = [s for s in self.sources if s['name'] in self.selected_sources]
        if not selected_entries:
            return [], set(), ""

        mode = (self.settings.get('multi_game_mode', 'all') or 'all').lower()
        if mode != 'single':
            game_names = {s['name'] for s in selected_entries if s.get('type') == 'Game'}
            return [s['id'] for s in selected_entries], game_names, ""

        game_entries = [s for s in selected_entries if s.get('type') == 'Game']
        game_names = sorted({s['name'] for s in game_entries})
        if len(game_names) <= 1:
            return [s['id'] for s in selected_entries], set(game_names), ""

        preferred_name = (self.settings.get('preferred_game_name', '') or '').strip()
        if preferred_name and preferred_name in game_names:
            chosen_game = preferred_name
            reason = "preferred title"
        else:
            newest = max(game_entries, key=lambda s: (self._source_pid(s), int(s.get('id', 0))))
            chosen_game = newest['name']
            reason = "newest active game"

        filtered_entries = [
            s for s in selected_entries
            if s.get('type') != 'Game' or s['name'] == chosen_game
        ]
        note = f"Focus mode kept only «{chosen_game}» ({reason})."
        return [s['id'] for s in filtered_entries], {chosen_game}, note

    def apply_routing(self):
        """Apply the selected audio routing"""
        import logging
        logger = logging.getLogger(__name__)
        
        if not self.selected_sources:
            QMessageBox.warning(self, "Warning", "Please select at least one audio source")
            return

        try:
            self.pipewire._update_steam_node()
            steam_node_id = self.pipewire.steam_node_id
            if not steam_node_id:
                QMessageBox.critical(
                    self, "Steam Not Found", 
                    "Steam recording node not detected.\n\n"
                    "Make sure:\n"
                    "• Steam is running\n"
                    "• Steam Game Recording is enabled for your game\n"
                    "  (Steam → Settings → Game Recording)\n"
                    "• Steam is configured to use PipeWire (not PulseAudio)\n\n"
                    "Check: systemctl --user status wireplumber"
                )
                return

            selected_source_ids, routed_game_names, routing_note = self._resolve_selected_sources_for_routing()
            if not selected_source_ids:
                QMessageBox.warning(self, "Warning", "Selected sources are no longer available. Refresh sources and try again.")
                return
            
            logger.debug(f"apply_routing: selected_sources={self.selected_sources}")
            logger.debug(f"apply_routing: all sources={[(s['id'], s['name']) for s in self.sources]}")
            logger.debug(f"apply_routing: selected_source_ids={selected_source_ids}")
            logger.debug(f"apply_routing: steam_node_id={steam_node_id}")

            success, message = self.pipewire.create_audio_routing(selected_source_ids, steam_node_id)
            
            if success:
                routed_line = ""
                if routed_game_names:
                    routed_line = f"\n\nRouted game audio: {self._format_game_names_line(sorted(routed_game_names))}"
                if routing_note:
                    routed_line += f"\n{routing_note}"
                QMessageBox.information(
                    self,
                    "Success",
                    f"Audio routing applied!\n{message}\n\n"
                    "The Current Routes section updates automatically; use it to verify."
                    f"{routed_line}",
                )
            else:
                extra = f"\n{routing_note}" if routing_note else ""
                QMessageBox.warning(self, "Partial Success", f"Some routes may have failed.\n{message}{extra}")
            
            # Small delay then update routes display
            self.route_check_timer = QTimer()
            self.route_check_timer.setSingleShot(True)
            self.route_check_timer.timeout.connect(self.update_current_routes)
            self.route_check_timer.start(500)  # 500ms delay
        except Exception as e:
            QMessageBox.critical(
                self, "Routing Failed", 
                f"Failed to create audio routes.\n\n"
                f"Error: {e}\n\n"
                f"Troubleshooting:\n"
                f"• Verify PipeWire is running: systemctl --user status wireplumber\n"
                f"• Check logs: ~/.cache/steam-audio-isolator/steam-audio-isolator.log\n"
                f"• Try running: pw-cli list-objects Node"
            )

    def clear_all_routes(self):
        """Clear all audio routes to Steam and restore sink routing"""
        import logging
        logger = logging.getLogger(__name__)
        
        reply = QMessageBox.question(
            self, "Confirm",
            "Disconnect all audio sources from Steam recording?\nThis will restore default sink-based routing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                success, message = self.pipewire.disconnect_all_from_steam()
                
                # Reconnect sink to restore default behavior
                sink_success, sink_message = self.pipewire.reconnect_sink_to_steam()
                logger.info(f"Sink reconnected after clear: {sink_message}")
                
                combined_msg = f"Routes cleared.\n{message}\n\nSink routing restored: {sink_message}"
                QMessageBox.information(self, "Success", combined_msg)
                self.update_current_routes()
            except Exception as e:
                QMessageBox.critical(
                    self, "Error", 
                    f"Failed to clear routes.\n\n"
                    f"Error: {e}\n\n"
                    f"Troubleshooting:\n"
                    f"• Check PipeWire status: systemctl --user status wireplumber\n"
                    f"• List active routes: pw-cli list-objects Link\n"
                    f"• Ensure Steam is running"
                )

    def update_current_routes(self, manual=False):
        """Refresh routes in a worker thread (timer + manual)."""
        if self.route_update_thread and self.route_update_thread.isRunning():
            return
        self._routes_manual_refresh = manual
        if manual and hasattr(self, "routes_status_label"):
            self.routes_status_label.setText("Refreshing…")

        self.route_update_thread = RouteRefreshThread(self.pipewire)
        self.route_update_thread.routes_updated.connect(self.on_routes_updated)
        self.route_update_thread.error_occurred.connect(self.on_route_error)
        self.route_update_thread.start()

    def on_routes_updated(self, routes):
        """Handle updated routes.

        Background polling runs every few seconds. Rebuilding the table and
        changing the status text on every poll makes the UI look like it is
        constantly refreshing, so only touch the widgets when the route list
        actually changed.
        """
        from datetime import datetime

        ts = datetime.now().strftime("%H:%M:%S")
        snapshot = tuple(
            (
                str(route.get("source_name", "")),
                str(route.get("source_node_id", "")),
                str(route.get("channel", "")),
                str(route.get("link_id", "")),
            )
            for route in routes
        )

        if snapshot == self._routes_snapshot:
            self.routes_status_label.setToolTip(f"Last checked at {ts}")
            if self._routes_manual_refresh:
                self._routes_manual_refresh = False
                self.routes_status_label.setText(
                    f"{len(routes)} link(s) to Steam recording"
                    if routes
                    else "No active routes to Steam recording."
                )
            return

        self._routes_snapshot = snapshot
        self._routes_manual_refresh = False

        if not routes:
            self.routes_table.setRowCount(0)
            self.routes_status_label.setText(
                "No active routes to Steam recording."
            )
            self.routes_status_label.setToolTip(f"Last changed at {ts}")
            self.routes_status_label.setStyleSheet("font-size: 11px;")
            return

        self.routes_table.setUpdatesEnabled(False)
        self.routes_table.setRowCount(len(routes))
        for row, route in enumerate(routes):
            source_name = str(route.get("source_name", ""))
            source_item = QTableWidgetItem(source_name)
            source_item.setToolTip(source_name)
            self.routes_table.setItem(row, 0, source_item)
            self.routes_table.setItem(
                row, 1, QTableWidgetItem(str(route.get("source_node_id", "")))
            )
            self.routes_table.setItem(
                row, 2, QTableWidgetItem(str(route.get("channel", "")))
            )
            self.routes_table.setItem(
                row, 3, QTableWidgetItem(str(route.get("link_id", "")))
            )
        self.routes_table.setUpdatesEnabled(True)
        self.routes_status_label.setText(
            f"{len(routes)} link(s) to Steam recording"
        )
        self.routes_status_label.setToolTip(f"Last changed at {ts}")
        self.routes_status_label.setStyleSheet("font-size: 11px;")

    def on_route_error(self, error):
        """Handle route update error"""
        error_snapshot = ("error", str(error))
        if error_snapshot == self._routes_snapshot:
            return
        self._routes_snapshot = error_snapshot
        self._routes_manual_refresh = False
        self.routes_table.setRowCount(0)
        self.routes_status_label.setText(f"Error loading routes: {error}")
        self.routes_status_label.setStyleSheet("font-size: 11px;")

    def update_system_info(self):
        """Update system information display"""
        info_lines = []
        
        try:
            info_lines.append("=== Steam Recording Node ===")
            steam_node = self.pipewire.get_recording_devices()
            if steam_node:
                for device in steam_node:
                    info_lines.append(f"ID: {device['id']}")
                    info_lines.append(f"Name: {device['name']}")
            else:
                info_lines.append("Steam node not found (is Steam running?)")
            
            info_lines.append("\n=== Detected Audio Sources ===")
            for source in self.sources:
                info_lines.append(f"ID: {source['id']}")
                info_lines.append(f"Name: {source['name']}")
                info_lines.append(f"Type: {source['type']}")
                info_lines.append(f"App: {source.get('app_name', 'Unknown')}")
                info_lines.append(f"Class: {source.get('media_class', 'Unknown')}")
                info_lines.append("")
        except Exception as e:
            info_lines.append(f"Error: {e}")
        
        self.info_text.setText("\n".join(info_lines))
    def on_settings_changed(self, new_settings):
        """Handle settings changes"""
        import logging
        logger = logging.getLogger(__name__)
        
        logger.debug(f"Settings updated: {new_settings}")
        
        # Update internal settings
        self.settings = new_settings
        
        # Update routing instructions based on auto_apply setting
        self._update_routing_instructions()

        if self.auto_detect_timer:
            self.auto_detect_timer.stop()
            self.start_auto_detect()
        self.start_routes_poll()
        
        # Update info note based on both restore_default_on_close and minimize_to_tray settings
        restore_on_close = new_settings.get('restore_default_on_close', True)
        minimize_to_tray = new_settings.get('minimize_to_tray', True)
        
        if minimize_to_tray:
            info_text = "Minimize to tray enabled. " + ("Quitting will restore default routing" if restore_on_close else "Quitting will keep current routing")
        else:
            info_text = "Closing will restore default routing" if restore_on_close else "Closing will keep current routing"
        
        self.info_note.setText(info_text)
    
    def _update_routing_instructions(self):
        """Update the compact routing hint and its detailed tooltip."""
        auto_apply = self.settings.get('auto_apply_games', True)
        focus_mode = (self.settings.get('multi_game_mode', 'all') or 'all').lower() == 'single'
        focus_line = (
            "🎯 <b>Multi-game mode:</b> Focus mode routes one selected game (preferred title or newest game)."
            if focus_mode
            else "🎯 <b>Multi-game mode:</b> All selected games are routed."
        )

        auto_label = "Auto-apply ON" if auto_apply else "Auto-apply OFF"
        mode_label = "Focus mode" if focus_mode else "All selected games"
        compact = (
            f"Select sources to capture in Steam recording. "
            f"<b>{auto_label}</b> · {mode_label}"
        )
        if not auto_apply:
            compact += " — use <b>Apply Routing</b>"

        if auto_apply:
            detail = (
                "Select audio sources you want to include in Steam recording.\n"
                "Only selected sources will be captured by Steam's game recording feature.\n\n"
                "🔄 Auto-apply is ENABLED - new games are automatically routed to Steam.\n"
                "You can click 'Apply Routing' to update connections at any time.\n"
                f"{focus_line}"
            )
        else:
            detail = (
                "Select audio sources you want to include in Steam recording.\n"
                "Only selected sources will be captured by Steam's game recording feature.\n\n"
                "💡 Auto-apply is DISABLED - new games are detected and selected, but NOT connected.\n"
                "Click 'Apply Routing' to activate the connections.\n"
                f"{focus_line}"
            )

        self.routing_instructions.setText(compact)
        self.routing_instructions.setToolTip(detail)