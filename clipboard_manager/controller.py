from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
import time
import threading
from typing import Optional

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from .config import AUTO_HIDE_ON_PASTE, default_hotkey
from .models import ParsedClipboardItem
from .repository import ClipRepository
from .services.clipboard_service import ClipboardService
from .services.focus_service import FocusService, FocusTarget
from .services.hotkey_service import HotkeyService
from .services.paste_service import PasteService
from .services.autostart_service import AutoStartService
from .services.update_service import UpdateService, consume_update_error, is_newer
from .services.diagnostic_service import set_diagnostic_logging
from .ui.main_window import MainWindow
from .ui.item_presenter import build_preview_card
from .ui.dialog_base import load_dialog_sizes_from_setting, dump_dialog_sizes_to_setting
from .ui.theme import (
    AppearanceSettings,
    default_appearance_settings,
    effective_appearance,
    normalize_accent_color,
    normalize_glass_strength,
    normalize_theme_mode,
    normalize_theme_style,
    normalize_hex_color,
    resolve_dark_mode,
)

logger = logging.getLogger(__name__)

# 数据库“虚胖”提醒：只有文件足够大、且大部分页已变成空闲页时才打扰用户。
VACUUM_HINT_MIN_BYTES = 400 * 1024 * 1024
VACUUM_HINT_MIN_FREE_BYTES = 300 * 1024 * 1024
VACUUM_HINT_FREE_RATIO = 0.4
VACUUM_HINT_COOLDOWN_SECONDS = 14 * 24 * 60 * 60
VACUUM_HINT_GROWTH = 1.5
VACUUM_HINT_DELAY_MS = 8000


class _ExportSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)


class _VacuumSignals(QObject):
    # AppController 不是 QObject，后台线程要回传结果只能借这个信号载体
    finished = Signal(int, int, str)


class _SearchSignals(QObject):
    # (代次, 关键词, 结果, 标签名映射)；代次不一致的过期结果会被直接丢弃
    finished = Signal(int, str, object, object)


class _SearchTask(QRunnable):
    def __init__(self, repository, query, limit, tab_name_map, generation, signals) -> None:
        super().__init__()
        self._repository = repository
        self._query = query
        self._limit = limit
        self._tab_name_map = tab_name_map
        self._generation = generation
        self._signals = signals

    def run(self) -> None:
        try:
            items = self._repository.search_items_all_tabs(self._query, limit=self._limit)
        except Exception:
            logger.exception("[Search] background search failed")
            items = []
        try:
            self._signals.finished.emit(
                self._generation,
                self._query,
                items,
                self._tab_name_map,
            )
        except Exception:
            logger.debug("[Search] emit result failed", exc_info=True)


class _ExportTask(QRunnable):
    def __init__(self, repository, tab_ids, path, signals) -> None:
        super().__init__()
        self._repository = repository
        self._tab_ids = list(tab_ids)
        self._path = path
        self._signals = signals
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            def progress(done: int, total: int) -> bool:
                self._signals.progress.emit(done, total)
                return not self._cancel_event.is_set()

            result = self._repository.export_tabs(
                self._tab_ids,
                self._path,
                progress_callback=progress,
            )
        except Exception as exc:
            logger.exception("[Export] export failed")
            self._signals.failed.emit(str(exc))
            return
        self._signals.finished.emit(result)


class AppController:
    def __init__(
        self,
        repository: ClipRepository,
        window: MainWindow,
        clipboard_service: ClipboardService,
        focus_service: FocusService,
        hotkey_service: HotkeyService,
        paste_service: PasteService,
    ) -> None:
        self._repository = repository
        self._window = window
        self._clipboard_service = clipboard_service
        self._focus_service = focus_service
        self._hotkey_service = hotkey_service
        self._capture_toggle_hotkey_text = (
            self._repository.get_setting("capture_toggle_hotkey") or "Ctrl+Shift+P"
        )
        self._capture_hotkey_service = HotkeyService(self._capture_toggle_hotkey_text)
        self._paste_service = paste_service
        self._autostart_service = AutoStartService()
        self._update_service = UpdateService()
        self._update_zip_path = ""
        self._auto_check_update = True
        self._diagnostic_logging = True
        self._capture_enabled = True
        self._always_on_top = False
        self._vacuum_signals = _VacuumSignals()
        self._vacuum_running = False
        self._vacuum_hint_pending = False
        self._maintenance_mode = False
        self._search_signals = _SearchSignals()
        self._search_generation = 0
        self._search_started_at = 0.0
        self._update_check_silent = False
        self._update_check_running = False
        self._update_download_running = False
        self._pending_focus_target: Optional[FocusTarget] = None
        self._auto_hide_on_paste = AUTO_HIDE_ON_PASTE
        self._capture_tab_id: Optional[int] = None
        self._search_query: str = ""
        self._items_cache: dict[int, list] = {}
        self._theme_mode: str = "follow_system"
        self._pending_items_refresh = False
        self._pending_items_refresh_tab: Optional[int] = None
        self._rich_segments_cache: dict[int, list[dict]] = {}
        self._rich_prewarm_queue: list[int] = []
        self._rich_prewarm_ids: set[int] = set()
        self._deleted_items_stack: list[list[dict]] = []
        self._rich_prewarm_timer = QTimer()
        self._rich_prewarm_timer.setSingleShot(True)
        self._rich_prewarm_timer.setInterval(80)
        self._rich_prewarm_timer.timeout.connect(self._prewarm_next_rich_batch)
        load_dialog_sizes_from_setting(self._repository.get_setting("dialog_sizes") or "")
        self._connect_signals()

    def initialize(self) -> None:
        if consume_update_error():
            QTimer.singleShot(
                800,
                lambda: self._window.show_error(
                    "上次更新未完成，已保留旧版本。\n"
                    "更新日志：%TEMP%\\clipnest-update.log"
                ),
            )
        self._auto_check_update = (
            self._repository.get_setting("auto_check_update") or "1"
        ) == "1"
        self._window.set_auto_check_update(self._auto_check_update)
        self._diagnostic_logging = (
            self._repository.get_setting("diagnostic_logging") or "1"
        ) == "1"
        set_diagnostic_logging(self._diagnostic_logging)
        self._capture_enabled = (
            self._repository.get_setting("capture_enabled") or "1"
        ) == "1"
        self._window.set_capture_enabled(self._capture_enabled)
        self._always_on_top = (
            self._repository.get_setting("always_on_top") or "0"
        ) == "1"
        self._window.set_always_on_top(self._always_on_top)
        self._window.set_capture_toggle_hotkey_text(self._capture_toggle_hotkey_text)
        self._window.set_data_stats_provider(self._collect_data_stats)
        self._window.set_item_drag_mime_provider(self._build_item_drag_mime)
        self._window.set_item_preview_provider(self._build_item_preview_card)
        # 启动稳定后再做一次低频检查，避免拖慢启动或抢走首次弹窗的焦点。
        QTimer.singleShot(VACUUM_HINT_DELAY_MS, self._check_database_bloat)
        if not self._capture_hotkey_service.start():
            logger.warning(
                "[Hotkey] capture toggle shortcut failed to register: %s",
                self._capture_hotkey_service.last_error,
            )
        if self._auto_check_update:
            QTimer.singleShot(3000, self._run_startup_update_check)

        tabs = self._repository.list_tabs()
        active_tab_id = self._parse_int_setting("active_tab_id")
        if not tabs:
            return
        if active_tab_id not in {tab.id for tab in tabs}:
            active_tab_id = tabs[0].id
            self._repository.set_setting("active_tab_id", str(active_tab_id))
        capture_tab_id = self._parse_int_setting("capture_tab_id")
        if capture_tab_id not in {tab.id for tab in tabs}:
            capture_tab_id = tabs[0].id
            self._repository.set_setting("capture_tab_id", str(capture_tab_id))
        self._capture_tab_id = capture_tab_id

        note_color = self._repository.get_setting("note_text_color") or "#1f2937"
        note_font_size = self._parse_int_setting("note_font_size")
        if note_font_size is None:
            note_font_size = 13
            self._repository.set_setting("note_font_size", str(note_font_size))
        note_font_size = max(10, min(28, note_font_size))
        self._repository.set_setting("note_text_color", note_color)
        pinned_color = self._normalize_hex(
            self._repository.get_setting("pinned_accent_color"),
            "#1fb8cb",
        )
        self._repository.set_setting("pinned_accent_color", pinned_color)

        self._window.set_tabs(tabs, active_tab_id)
        self._window.set_capture_tab(capture_tab_id, self._tab_name(tabs, capture_tab_id))
        self._load_tab_capacities()
        self._window.set_capture_tab_max(self._repository.get_tab_capacity(capture_tab_id))
        self._window.set_note_style(note_color, note_font_size)
        self._window.set_pinned_style(pinned_color)
        self._window.set_hotkey_text(self._hotkey_service.hotkey_text)
        autostart_enabled = self._autostart_service.is_enabled()
        self._window.set_autostart_state(autostart_enabled)

        appearance = self._load_appearance_settings()
        self._save_appearance_settings(appearance)
        self._theme_mode = normalize_theme_mode(self._repository.get_setting("theme_mode"))
        self._apply_theme_for_current_mode()
        try:
            style_hints = QGuiApplication.styleHints()
            color_signal = getattr(style_hints, "colorSchemeChanged", None)
            if color_signal is not None:
                color_signal.connect(self._on_system_color_scheme_changed)
        except Exception:
            logger.exception("[Theme] failed to connect colorSchemeChanged")
        splitter_sizes = self._parse_splitter_sizes_setting()
        if splitter_sizes is not None:
            self._window.set_main_splitter_sizes(splitter_sizes[0], splitter_sizes[1])
        geometry_hex = self._repository.get_setting("main_window_geometry") or ""
        if geometry_hex:
            self._window.restore_window_geometry(geometry_hex)

        if self._hotkey_service.last_error:
            fallback = default_hotkey()
            ok, error = self._hotkey_service.update_hotkey(fallback)
            if ok:
                self._repository.set_setting("hotkey", fallback)
                self._window.set_hotkey_text(fallback)
                self._window.show_info(
                    "已自动恢复默认快捷键。你可以在右上角设置菜单中重新配置。"
                )
            else:
                self._window.show_error(
                    "全局快捷键监听失败："
                    f"{self._hotkey_service.last_error or error or '未知错误'}"
                )
                if sys.platform == "darwin":
                    self._window.show_info(FocusService.accessibility_hint())

    def shutdown(self) -> None:
        self._hotkey_service.stop()
        self._capture_hotkey_service.stop()
        try:
            self._clipboard_service.shutdown()
        except Exception:
            logger.debug("[Clipboard] shutdown failed", exc_info=True)
        try:
            self._repository.set_setting("dialog_sizes", dump_dialog_sizes_to_setting())
        except Exception:
            logger.exception("[UI] save dialog sizes failed")
        try:
            self._repository.set_setting("main_window_geometry", self._window.save_window_geometry())
        except Exception:
            logger.exception("[UI] save main window geometry failed")
        self._repository.close()

    def _connect_signals(self) -> None:
        self._clipboard_service.parsed_captured.connect(self._on_clipboard_parsed_captured)
        self._hotkey_service.hotkey_pressed.connect(self._on_hotkey_pressed)
        self._window.window_shown.connect(self._on_window_shown)
        self._window.always_on_top_changed.connect(self._on_always_on_top_changed)
        self._window.capture_enabled_changed.connect(self._on_capture_enabled_changed)
        self._window.tray_theme_change_requested.connect(
            self._on_tray_theme_change_requested
        )
        self._capture_hotkey_service.hotkey_pressed.connect(self._on_capture_hotkey_pressed)
        self._window.clear_all_data_requested.connect(self._on_clear_all_data)
        self._window.vacuum_database_requested.connect(self._on_vacuum_database_requested)
        self._vacuum_signals.finished.connect(self._on_vacuum_finished)
        self._search_signals.finished.connect(self._on_search_finished)

        self._window.tab_selected.connect(self._on_tab_selected)
        self._window.tab_order_changed.connect(self._on_tab_order_changed)
        self._window.item_order_changed.connect(self._on_item_order_changed)
        self._window.create_tab_requested.connect(self._on_create_tab)
        self._window.rename_tab_requested.connect(self._on_rename_tab)
        self._window.delete_tab_requested.connect(self._on_delete_tab)
        self._window.add_item_requested.connect(self._on_add_item)
        self._window.add_bundle_item_requested.connect(self._on_add_bundle_item)
        self._window.add_mixed_item_requested.connect(self._on_add_mixed_item)
        self._window.edit_item_requested.connect(self._on_edit_item)
        self._window.edit_item_image_requested.connect(self._on_edit_item_image)
        self._window.edit_bundle_requested.connect(self._on_edit_bundle)
        self._window.edit_note_requested.connect(self._on_edit_note)
        self._window.item_pin_change_requested.connect(self._on_item_pin_change_requested)
        self._window.delete_items_requested.connect(self._on_delete_items)
        self._window.undo_delete_requested.connect(self._on_undo_delete_requested)
        self._window.clear_items_requested.connect(self._on_clear_items)
        self._window.move_items_requested.connect(self._on_move_items_to_tab)
        self._window.item_activated.connect(self._on_item_activated)
        self._window.item_paste_text_requested.connect(
            self._on_item_paste_text_requested
        )
        self._window.settings_save_requested.connect(self._on_settings_save_requested)
        self._window.export_requested.connect(self._on_export_requested)
        self._window.import_requested.connect(self._on_import_requested)
        self._window.search_text_changed.connect(self._on_search_text_changed)
        self._window.splitter_sizes_changed.connect(self._on_splitter_sizes_changed)
        self._window.start_inline_edit_requested.connect(self._on_start_inline_edit)
        self._window.save_inline_edit_requested.connect(self._on_save_inline_edit)
        self._window.check_update_requested.connect(self._on_check_update_requested)
        self._window.update_download_requested.connect(self._on_update_download_requested)
        self._window.update_install_requested.connect(self._on_update_install_requested)
        self._update_service.check_succeeded.connect(self._on_update_check_succeeded)
        self._update_service.check_failed.connect(self._on_update_check_failed)
        self._update_service.download_progress.connect(self._window.show_update_progress)
        self._update_service.download_succeeded.connect(self._on_update_download_succeeded)
        self._update_service.download_failed.connect(self._on_update_download_failed)

    @staticmethod
    def _parse_int_raw(raw: Optional[str]) -> Optional[int]:
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    @staticmethod
    def _parse_bool_raw(raw: Optional[str], default: bool) -> bool:
        if raw is None:
            return bool(default)
        value = raw.strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return True
        if value in {"0", "false", "no", "off"}:
            return False
        return bool(default)

    def _parse_int_setting(self, key: str) -> Optional[int]:
        return self._parse_int_raw(self._repository.get_setting(key))

    def _parse_splitter_sizes_setting(self) -> Optional[tuple[int, int]]:
        value = (self._repository.get_setting("main_splitter_sizes") or "").strip()
        if value == "":
            return None
        parts = value.split(",")
        if len(parts) != 2:
            return None
        try:
            left = max(0, int(parts[0].strip()))
            right = max(0, int(parts[1].strip()))
        except ValueError:
            return None
        if left == 0 and right == 0:
            return None
        return left, right

    def _parse_bool_setting(self, key: str, default: bool) -> bool:
        return self._parse_bool_raw(self._repository.get_setting(key), default)

    @staticmethod
    def _normalize_hex(value: Optional[str], fallback: str) -> str:
        text = (value or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
            return text.lower()
        return normalize_hex_color("", fallback)

    def _load_appearance_settings(self) -> AppearanceSettings:
        defaults = default_appearance_settings()
        raw = self._repository.get_settings(
            (
                "appearance_window_bg",
                "appearance_font_size",
                "appearance_item_bg",
                "appearance_item_selected_bg",
                "appearance_show_scrollbar",
                "appearance_item_antialias",
                "appearance_theme_style",
                "appearance_accent_color",
                "appearance_backdrop_blur",
                "appearance_show_item_type",
            )
        )
        font_size = self._parse_int_raw(raw.get("appearance_font_size"))
        if font_size is None:
            font_size = defaults.font_size
        return AppearanceSettings(
            window_bg=self._normalize_hex(
                raw.get("appearance_window_bg"),
                defaults.window_bg,
            ),
            font_size=max(10, min(28, int(font_size))),
            item_bg=self._normalize_hex(
                raw.get("appearance_item_bg"),
                defaults.item_bg,
            ),
            item_selected_bg=self._normalize_hex(
                raw.get("appearance_item_selected_bg"),
                defaults.item_selected_bg,
            ),
            show_scrollbar=self._parse_bool_raw(
                raw.get("appearance_show_scrollbar"),
                defaults.show_scrollbar,
            ),
            item_antialias=self._parse_bool_raw(
                raw.get("appearance_item_antialias"),
                defaults.item_antialias,
            ),
            theme_style=normalize_theme_style(raw.get("appearance_theme_style")),
            # 玻璃强度设置项已移除，统一使用「通透」。
            glass_strength="transparent",
            accent_color=normalize_accent_color(raw.get("appearance_accent_color")),
            backdrop_blur=self._parse_bool_raw(
                raw.get("appearance_backdrop_blur"),
                defaults.backdrop_blur,
            ),
            show_item_type=self._parse_bool_raw(
                raw.get("appearance_show_item_type"),
                defaults.show_item_type,
            ),
        )

    def _save_appearance_settings(self, appearance: AppearanceSettings) -> None:
        self._repository.set_settings(
            {
                "appearance_window_bg": appearance.window_bg,
                "appearance_font_size": str(int(appearance.font_size)),
                "appearance_item_bg": appearance.item_bg,
                "appearance_item_selected_bg": appearance.item_selected_bg,
                "appearance_show_scrollbar": "1" if appearance.show_scrollbar else "0",
                "appearance_item_antialias": "1" if appearance.item_antialias else "0",
                "appearance_theme_style": appearance.theme_style,
                "appearance_glass_strength": appearance.glass_strength,
                "appearance_accent_color": appearance.accent_color,
                "appearance_backdrop_blur": "1" if appearance.backdrop_blur else "0",
                "appearance_show_item_type": "1" if appearance.show_item_type else "0",
            }
        )

    def _system_dark(self) -> bool:
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
        except Exception:
            return False
        return scheme == Qt.ColorScheme.Dark

    def _apply_theme_for_current_mode(self) -> None:
        user_appearance = self._load_appearance_settings()
        self._window.set_user_appearance(user_appearance)
        self._window.set_theme_mode(self._theme_mode)
        effective = effective_appearance(self._theme_mode, user_appearance, self._system_dark())
        self._window.set_appearance(effective)
        logger.info("[Theme] applied mode=%s dark=%s", self._theme_mode, resolve_dark_mode(self._theme_mode, self._system_dark()))

    def _on_system_color_scheme_changed(self, _scheme) -> None:
        mode = normalize_theme_mode(self._repository.get_setting("theme_mode"))
        if mode != "follow_system":
            return
        self._theme_mode = mode
        self._apply_theme_for_current_mode()

    def _on_tray_theme_change_requested(self, mode: str) -> None:
        normalized = normalize_theme_mode(mode)
        if normalized == self._theme_mode:
            return
        self._theme_mode = normalized
        self._repository.set_setting("theme_mode", normalized)
        self._apply_theme_for_current_mode()

    def _on_hotkey_pressed(self) -> None:
        logger.info("[Hotkey] showClipboardPanel from globalShortcut")
        logger.info(
            "[Hotkey] showClipboardPanel enter window_exists=%s visible_before=%s active_before=%s minimized_before=%s",
            self._window is not None,
            self._window.isVisible(),
            self._window.isActiveWindow(),
            bool(self._window.windowState() & Qt.WindowState.WindowMinimized),
        )
        if self._window.should_toggle_hide_on_hotkey():
            self._window.hide_panel("hotkey_toggle")
            self._pending_focus_target = None
            logger.info("[Hotkey] panel hidden by toggle logic")
            return
        self._pending_focus_target = self._focus_service.capture_current_target()
        try:
            self._window.show_for_quick_paste()
        except Exception:
            logger.exception("[Hotkey] showClipboardPanel failed during show_for_quick_paste")
            return
        logger.info(
            "[Hotkey] showClipboardPanel exit visible_after=%s active_after=%s minimized_after=%s",
            self._window.isVisible(),
            self._window.isActiveWindow(),
            bool(self._window.windowState() & Qt.WindowState.WindowMinimized),
        )

    def _on_tab_selected(self, tab_id: int) -> None:
        self._repository.set_setting("active_tab_id", str(tab_id))
        self._window.hide_inline_editor()
        self._clear_rich_prewarm()
        self._refresh_items(tab_id)

    def _on_search_text_changed(self, query: str) -> None:
        self._search_query = (query or "").strip()
        self._refresh_items(self._window.current_tab_id())

    def _on_splitter_sizes_changed(self, value: str) -> None:
        clean_value = (value or "").strip()
        if clean_value == "":
            return
        self._repository.set_setting("main_splitter_sizes", clean_value)

    def _apply_capture_enabled(self, enabled: bool, *, notify: bool) -> None:
        enabled = bool(enabled)
        self._capture_enabled = enabled
        self._repository.set_setting("capture_enabled", "1" if enabled else "0")
        self._window.set_capture_enabled(enabled)
        if notify:
            if enabled:
                self._window.show_info("已开启剪贴板监听。")
            else:
                self._window.show_info("已暂停剪贴板监听，新的复制内容不会再保存。")

    def _on_capture_enabled_changed(self, enabled: bool) -> None:
        self._apply_capture_enabled(enabled, notify=True)

    def _on_always_on_top_changed(self, enabled: bool) -> None:
        """Persist the pin button state so it survives a restart."""
        self._always_on_top = bool(enabled)
        self._repository.set_setting(
            "always_on_top", "1" if self._always_on_top else "0"
        )

    def _on_capture_hotkey_pressed(self) -> None:
        self._apply_capture_enabled(not self._capture_enabled, notify=True)

    def _build_item_drag_mime(self, item_ids: list[int]):
        from PySide6.QtCore import QByteArray, QMimeData, QUrl
        from PySide6.QtGui import QImage

        mime = QMimeData()
        texts: list[str] = []
        urls: list[QUrl] = []
        html_text = ""
        image = None
        raw_parts: list[tuple[str, bytes]] = []
        for raw_item_id in item_ids:
            item = self._repository.get_item(int(raw_item_id))
            if item is None:
                continue
            payload = self._repository.get_item_payload_typed(int(raw_item_id)) or {}
            content_type = str(item.content_type)
            if content_type == "files":
                paths = [
                    str(path)
                    for path in (payload.get("file_paths") or [])
                    if str(path).strip()
                ]
                urls.extend(QUrl.fromLocalFile(path) for path in paths)
                if paths:
                    texts.append("\n".join(paths))
            elif content_type == "image":
                blob = payload.get("image_blob")
                if isinstance(blob, (bytes, bytearray)):
                    candidate = QImage()
                    if candidate.loadFromData(bytes(blob), "PNG"):
                        image = candidate
            elif content_type == "html":
                html_text = str(payload.get("html_text") or "")
                plain = str(payload.get("plain_text") or item.text or "")
                if plain:
                    texts.append(plain)
            elif content_type == "raw_snapshot":
                for part in payload.get("raw_parts") or []:
                    mime_type = str(
                        part.get("mime_type") if isinstance(part, dict) else ""
                    )
                    blob = part.get("payload_blob") if isinstance(part, dict) else b""
                    if mime_type and blob:
                        raw_parts.append((mime_type, bytes(blob)))
                    if mime_type.lower().startswith("text/plain") and blob:
                        texts.append(bytes(blob).decode("utf-8", "replace"))
            else:
                text = str(
                    payload.get("plain_text")
                    or item.plain_text
                    or item.text
                    or ""
                )
                if text:
                    texts.append(text)

        plain_text = "\n".join(text for text in texts if text)
        if urls:
            mime.setUrls(urls)
        if plain_text:
            mime.setText(plain_text)
        if html_text and len(item_ids) == 1 and not urls and image is None:
            mime.setHtml(html_text)
        if image is not None and len(item_ids) == 1 and not plain_text and not urls:
            mime.setImageData(image)
        for mime_type, blob in raw_parts:
            mime.setData(mime_type, QByteArray(blob))
        return mime if mime.formats() else None

    def _build_item_preview_card(self, item_id: int):
        item = self._repository.get_item(int(item_id))
        if item is None:
            return None
        return build_preview_card(item)

    def _collect_data_stats(self) -> dict:
        stats = self._repository.stats()
        stats["data_dir"] = str(self._repository.db_path.parent)
        return stats

    def _on_clear_all_data(self) -> None:
        ok = self._window.confirm(
            "清空所有数据",
            "确认删除所有标签页中的全部条目吗？此操作不可恢复，标签页会保留。",
        )
        if not ok:
            return
        try:
            self._repository.clear_all_items()
        except Exception as exc:
            self._window.show_error(f"清空数据失败：{exc}")
            return
        self._clear_rich_prewarm()
        self._items_cache.clear()
        self._refresh_tabs()
        self._window.show_info("已清空所有条目。")
        self._window.refresh_settings_data_stats()

    def _check_database_bloat(self) -> None:
        """启动后检查数据库是否被已删除内容撑大，必要时提醒压缩一次。"""
        if self._vacuum_running or self._maintenance_mode:
            return
        try:
            layout = self._repository.file_layout()
        except Exception:  # noqa: BLE001 - 检测失败不应影响正常使用
            logger.debug("[Data] bloat check failed", exc_info=True)
            return
        total_bytes = int(layout.get("total_bytes") or 0)
        free_bytes = int(layout.get("free_bytes") or 0)
        if (
            total_bytes < VACUUM_HINT_MIN_BYTES
            or free_bytes < VACUUM_HINT_MIN_FREE_BYTES
            or free_bytes < total_bytes * VACUUM_HINT_FREE_RATIO
        ):
            return
        if not self._should_hint_vacuum(total_bytes):
            return
        if not self._window.isVisible():
            # 窗口没显示时先记下，等用户下次打开再问，避免弹窗把焦点抢回来。
            self._vacuum_hint_pending = True
            return
        self._remember_vacuum_hint(total_bytes)
        self._prompt_vacuum_bloat(total_bytes, free_bytes)

    def _should_hint_vacuum(self, total_bytes: int) -> bool:
        raw = self._repository.get_setting("vacuum_reminder") or ""
        if not raw:
            return True
        try:
            data = json.loads(raw)
            last_at = float(data.get("at") or 0)
            last_bytes = int(data.get("bytes") or 0)
        except (TypeError, ValueError):
            return True
        if time.time() - last_at >= VACUUM_HINT_COOLDOWN_SECONDS:
            return True
        # 文件又明显变大才再次提醒，避免每次启动都问一遍。
        return last_bytes > 0 and total_bytes >= last_bytes * VACUUM_HINT_GROWTH

    def _remember_vacuum_hint(self, total_bytes: int) -> None:
        payload = json.dumps({"at": time.time(), "bytes": int(total_bytes)})
        try:
            self._repository.set_setting("vacuum_reminder", payload)
        except Exception:  # noqa: BLE001 - 只是提示记录，失败可忽略
            logger.debug("[Data] failed to remember vacuum hint", exc_info=True)

    def _prompt_vacuum_bloat(self, total_bytes: int, free_bytes: int) -> None:
        total_gb = total_bytes / (1024**3)
        free_gb = free_bytes / (1024**3)
        ok = self._window.confirm(
            "数据库占用偏高",
            f"数据库已占用 {total_gb:.1f} GB，其中约 {free_gb:.1f} GB 是删除条目后"
            "留下的空闲空间。\n"
            "现在整理一次可以立刻把这部分空间还给硬盘，大库可能需要几分钟。\n"
            "整理期间无法复制新内容，也可以稍后在「设置 → 数据」里手动压缩。",
            confirm_text="立即压缩",
            destructive=False,
        )
        if ok:
            self._start_vacuum()

    def _on_vacuum_database_requested(self) -> None:
        if self._vacuum_running:
            return
        ok = self._window.confirm(
            "压缩数据库",
            "整理数据库，并把已删除条目占用的空间真正还给硬盘。\n"
            "数据库较大时可能需要几分钟，期间请不要复制内容。是否继续？",
            confirm_text="压缩",
            destructive=False,
        )
        if not ok:
            return
        self._start_vacuum()

    def _start_vacuum(self) -> None:
        if self._vacuum_running:
            return
        self._vacuum_running = True
        self._maintenance_mode = True
        self._window.show_vacuum_progress()

        def work() -> None:
            try:
                before, after = self._repository.vacuum_database()
            except Exception as exc:  # noqa: BLE001 - 后台线程必须把错误带回主线程
                logger.exception("[Data] vacuum failed")
                self._vacuum_signals.finished.emit(0, 0, str(exc))
            else:
                self._vacuum_signals.finished.emit(int(before), int(after), "")

        threading.Thread(target=work, name="clipnest-vacuum", daemon=True).start()

    def _on_vacuum_finished(self, before: int, after: int, error: str) -> None:
        self._vacuum_running = False
        self._maintenance_mode = False
        self._window.finish_vacuum_progress(before, after, error)
        if not error:
            self._items_cache.clear()
            self._refresh_tabs()
            self._window.refresh_settings_data_stats()

    def _on_autostart_change_requested(self, enabled: bool) -> None:
        error = self._autostart_service.set_enabled(enabled)
        if error:
            self._window.show_error(f"设置开机自启失败：{error}")
            self._window.set_autostart_state(not enabled)
            return
        actual = self._autostart_service.is_enabled()
        self._window.set_autostart_state(actual)
        if actual:
            self._window.show_info("已开启开机自启动。")
        else:
            self._window.show_info("已关闭开机自启动。")

    def _on_appearance_change_requested(self, appearance: AppearanceSettings) -> None:
        defaults = default_appearance_settings()
        normalized = AppearanceSettings(
            window_bg=self._normalize_hex(appearance.window_bg, defaults.window_bg),
            font_size=max(10, min(28, int(appearance.font_size))),
            item_bg=self._normalize_hex(appearance.item_bg, defaults.item_bg),
            item_selected_bg=self._normalize_hex(
                appearance.item_selected_bg,
                defaults.item_selected_bg,
            ),
            show_scrollbar=bool(appearance.show_scrollbar),
            item_antialias=bool(appearance.item_antialias),
            theme_style=normalize_theme_style(appearance.theme_style),
            glass_strength=normalize_glass_strength(appearance.glass_strength),
            accent_color=normalize_accent_color(appearance.accent_color),
            backdrop_blur=bool(getattr(appearance, "backdrop_blur", True)),
            show_item_type=bool(getattr(appearance, "show_item_type", False)),
        )
        try:
            self._save_appearance_settings(normalized)
        except Exception as exc:
            self._window.show_error(f"应用外观设置失败：{exc}")

    def _on_tab_order_changed(self, tab_ids: list[int]) -> None:
        if not tab_ids:
            return
        # 注意：成功后不要刷新界面——用户刚拖完，列表顺序本就正确，
        # 重建模型若发生在拖拽过程中会弄丢条目。仅保存数据库顺序。
        try:
            self._repository.reorder_tabs(tab_ids)
        except Exception as exc:
            self._window.show_error(f"保存标签顺序失败：{exc}")
            self._refresh_tabs(active_tab_id=self._window.current_tab_id())

    def _on_item_order_changed(self, item_ids: list[int], tab_id: int) -> None:
        if not item_ids:
            return
        current_tab_id = self._window.current_tab_id()
        if self._search_query:
            return
        try:
            self._repository.reorder_items(tab_id, item_ids)
        except ValueError:
            self._invalidate_items_cache(current_tab_id)
            self._refresh_items(current_tab_id)
            return
        except Exception as exc:
            self._window.show_error(f"保存条目顺序失败：{exc}")
            self._invalidate_items_cache(current_tab_id)
            self._refresh_items(current_tab_id)
            return
        self._invalidate_items_cache(current_tab_id)
        self._window.finish_item_reorder(item_ids)

    def _on_create_tab(self, name: str) -> None:
        try:
            tab = self._repository.create_tab(name)
        except Exception as exc:
            self._window.show_error(f"创建标签页失败：{exc}")
            return
        self._invalidate_items_cache()
        self._refresh_tabs(active_tab_id=tab.id)

    def _on_rename_tab(self, tab_id: int, name: str) -> None:
        try:
            self._repository.rename_tab(tab_id, name)
        except Exception as exc:
            self._window.show_error(f"重命名失败：{exc}")
            return
        self._refresh_tabs(active_tab_id=tab_id)

    def _on_delete_tab(self, tab_id: int) -> None:
        tabs = self._repository.list_tabs()
        if len(tabs) <= 1:
            self._window.show_error("至少保留一个标签页。")
            return

        item_count = self._repository.tab_item_count(tab_id)
        if item_count > 0:
            ok = self._window.confirm(
                "删除标签页",
                f"该标签页包含 {item_count} 条记录，确认删除吗？",
            )
            if not ok:
                return
        try:
            self._repository.delete_tab(tab_id)
        except Exception as exc:
            self._window.show_error(f"删除标签页失败：{exc}")
            return
        self._invalidate_items_cache(tab_id)

        remaining_tabs = self._repository.list_tabs()
        next_tab_id = remaining_tabs[0].id if remaining_tabs else None
        if self._capture_tab_id == tab_id and next_tab_id is not None:
            self._capture_tab_id = next_tab_id
            self._repository.set_setting("capture_tab_id", str(next_tab_id))
            self._window.show_info(
                f"监听存储标签已自动切换为：{self._tab_name(remaining_tabs, next_tab_id)}"
            )
        self._refresh_tabs(active_tab_id=next_tab_id)

    def _on_add_item(self, text: str) -> None:
        tab_id = self._window.current_tab_id()
        if tab_id is None:
            return
        self._repository.upsert_text_item(tab_id, text)
        self._invalidate_items_cache(tab_id)
        self._refresh_items(tab_id)

    def _on_add_bundle_item(self, text: str, images: list[dict], note: str) -> None:
        tab_id = self._window.current_tab_id()
        if tab_id is None:
            return
        try:
            item = self._repository.create_bundle_item(tab_id, text, images, note=note)
        except Exception as exc:
            self._window.show_error(f"创建复合条目失败：{exc}")
            return
        if item is None:
            self._window.show_error("创建失败：请至少添加一张图片。")
            return
        self._invalidate_rich_cache(item.id)
        self._invalidate_items_cache(tab_id)
        self._refresh_items(tab_id)

    def _on_add_mixed_item(self, segments: object, note: str) -> None:
        tab_id = self._window.current_tab_id()
        if tab_id is None:
            return
        if not isinstance(segments, list):
            self._window.show_error("创建失败：图文内容格式错误。")
            return
        try:
            item = self._repository.create_mixed_item(tab_id, segments, note=note)
        except Exception as exc:
            self._window.show_error(f"创建图文条目失败：{exc}")
            return
        if any(isinstance(seg, dict) and str(seg.get("type") or "").lower() == "image" for seg in segments):
            self._rich_segments_cache[int(item.id)] = list(segments)
            self._paste_service.prepare_mixed_segments(list(segments))
        self._invalidate_items_cache(tab_id)
        self._refresh_items(tab_id)

    def _on_edit_item(self, item_id: int, text: str, note: str) -> None:
        try:
            self._repository.update_item_text(item_id, text, note=note)
        except Exception as exc:
            self._window.show_error(f"编辑失败：{exc}")
            return
        self._invalidate_rich_cache(item_id)
        tab_id = self._window.current_tab_id()
        if tab_id is not None:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(tab_id)

    def _on_edit_item_image(
        self,
        item_id: int,
        image_bytes: bytes,
        mime_type: str,
        width: int,
        height: int,
        note: str,
    ) -> None:
        try:
            self._repository.update_item_image(
                item_id=item_id,
                image_bytes=image_bytes,
                mime_type=mime_type,
                width=width,
                height=height,
                note=note,
            )
        except Exception as exc:
            self._window.show_error(f"编辑失败：{exc}")
            return
        self._invalidate_rich_cache(item_id)
        tab_id = self._window.current_tab_id()
        if tab_id is not None:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(tab_id)

    def _on_edit_bundle(self, item_id: int) -> None:
        result = self._repository.get_bundle_item(item_id)
        if result is None:
            self._window.show_error("未找到复合条目。")
            return
        item, bundle_images = result
        initial_images = [
            {
                "image_blob": img.image_blob,
                "mime_type": img.mime_type or "image/png",
                "width": img.width or 0,
                "height": img.height or 0,
            }
            for img in bundle_images
        ]
        accepted, new_text, new_images, new_note = self._window.prompt_bundle_edit(
            item.text,
            initial_images,
            item.note,
        )
        if not accepted:
            return
        try:
            self._repository.update_bundle_item(item_id, new_text, new_images, note=new_note)
        except Exception as exc:
            self._window.show_error(f"编辑失败：{exc}")
            return
        self._invalidate_rich_cache(item_id)
        current_tab_id = self._window.current_tab_id()
        if current_tab_id is not None:
            self._invalidate_items_cache(current_tab_id)
            self._refresh_items(current_tab_id)

    def _on_start_inline_edit(self, item_id: int) -> None:
        item = self._repository.get_item(item_id)
        if item is None:
            self._window.show_error("未找到条目。")
            return
        segments = self._build_inline_segments(item)
        self._window.show_inline_editor(item_id, segments)

    def _on_save_inline_edit(self, item_id: int, segments: object) -> None:
        if not isinstance(segments, list):
            self._window.show_error("编辑内容格式错误。")
            return
        try:
            self._repository.update_item_mixed(item_id, segments)
        except Exception as exc:
            self._window.show_error(f"保存失败：{exc}")
            return
        if any(isinstance(seg, dict) and str(seg.get("type") or "").lower() == "image" for seg in segments):
            self._rich_segments_cache[int(item_id)] = list(segments)
            self._paste_service.prepare_mixed_segments(list(segments))
        else:
            self._invalidate_rich_cache(item_id)
        tab_id = self._window.current_tab_id()
        if tab_id is not None:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(tab_id)
        self._window.hide_inline_editor()

    def _build_inline_segments(self, item) -> list[dict]:
        if item.content_type == "rich":
            segments = self._repository.get_item_rich_segments(item.id)
            if segments:
                return segments
            payload = self._repository.get_item_payload_typed(item.id) or {}
            text_value = str(payload.get("plain_text") or payload.get("text") or "")
            return [{"type": "text", "content": text_value}] if text_value else []

        if item.content_type == "bundle":
            result = self._repository.get_bundle_item(item.id)
            if result is None:
                return [{"type": "text", "content": item.text}] if item.text else []
            _, bundle_images = result
            segments: list[dict] = []
            if item.text.strip():
                segments.append({"type": "text", "content": item.text.strip()})
            for idx, img in enumerate(bundle_images):
                if segments:
                    tail = segments[-1]
                    if tail.get("type") != "text" or not str(tail.get("content") or "").endswith("\n"):
                        segments.append({"type": "text", "content": "\n"})
                segments.append(
                    {
                        "type": "image",
                        "image_blob": img.image_blob,
                        "mime_type": img.mime_type or "image/png",
                        "width": int(img.width or 0),
                        "height": int(img.height or 0),
                    }
                )
                if idx < len(bundle_images) - 1:
                    segments.append({"type": "text", "content": "\n"})
            return segments

        if item.content_type == "image":
            payload = self._repository.get_item_payload(item.id)
            if payload:
                return [
                    {
                        "type": "image",
                        "image_blob": payload,
                        "mime_type": item.mime_type or "image/png",
                        "width": int(item.width or 0),
                        "height": int(item.height or 0),
                    }
                ]
            return []

        payload = self._repository.get_item_payload_typed(item.id) or {}
        text_value = str(payload.get("plain_text") or payload.get("text") or item.text or "")
        if text_value.strip() == "":
            return []
        return [{"type": "text", "content": text_value}]

    def _on_delete_items(self, item_ids: list[int]) -> None:
        snapshots: list[dict] = []
        deleted_tab_ids: set[int] = set()
        for raw_item_id in item_ids:
            item_id = int(raw_item_id)
            snapshot = self._repository.delete_item_with_snapshot(item_id)
            if snapshot is None:
                continue
            snapshots.append(snapshot)
            raw_tab_id = (snapshot.get("item") or {}).get("tab_id")
            if raw_tab_id is not None:
                deleted_tab_ids.add(int(raw_tab_id))
            self._invalidate_rich_cache(item_id)
        if not snapshots:
            self._window.show_error("未找到要删除的条目。")
            return
        self._deleted_items_stack.append(snapshots)
        if len(self._deleted_items_stack) > 20:
            del self._deleted_items_stack[:-20]
        # 搜索模式下的多选可能横跨多个标签页，缓存要逐页失效，
        # 否则切回其它标签页仍会看到已删除的条目。
        for deleted_tab_id in deleted_tab_ids:
            self._invalidate_items_cache(deleted_tab_id)
        tab_id = self._window.current_tab_id()
        if tab_id is not None:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(tab_id)
        if len(snapshots) > 1:
            self._window.show_info(f"已删除 {len(snapshots)} 条，按 Ctrl+Z 可撤销。")
        else:
            self._window.show_info("已删除，按 Ctrl+Z 可撤销。")

    def _on_undo_delete_requested(self) -> None:
        if not self._deleted_items_stack:
            self._window.show_info("没有可撤销的删除。")
            return
        snapshots = self._deleted_items_stack.pop()
        restored_items = []
        failed = 0
        for snapshot in snapshots:
            try:
                restored = self._repository.restore_deleted_item(snapshot)
            except Exception:
                restored = None
            if restored is None:
                failed += 1
                continue
            restored_items.append(restored)
            self._invalidate_rich_cache(restored.id)
        if not restored_items:
            self._window.show_error("撤销删除失败：条目已存在或数据缺失。")
            return
        target_tab_id = restored_items[-1].tab_id
        for item in restored_items:
            self._invalidate_items_cache(item.tab_id)
        self._window.focus_item_after_refresh(restored_items[-1].id)
        if self._window.current_tab_id() != target_tab_id:
            self._refresh_tabs(active_tab_id=target_tab_id)
        else:
            self._refresh_items(target_tab_id)
        if failed:
            self._window.show_warning(
                f"已撤销 {len(restored_items)} 条删除，{failed} 条因内容重复未能恢复。"
            )
        elif len(restored_items) > 1:
            self._window.show_info(f"已撤销删除（{len(restored_items)} 条）。")
        else:
            self._window.show_info("已撤销删除。")

    def _on_edit_note(self, item_id: int, note: str) -> None:
        try:
            self._repository.update_item_note(item_id, note)
        except Exception as exc:
            self._window.show_error(f"备注保存失败：{exc}")
            return
        tab_id = self._window.current_tab_id()
        if tab_id is not None:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(tab_id)

    def _on_item_pin_change_requested(self, item_id: int, pinned: bool) -> None:
        try:
            item = self._repository.set_item_pinned(item_id, pinned)
        except Exception as exc:
            self._window.show_error(f"置顶失败：{exc}")
            return
        self._invalidate_items_cache(item.tab_id)
        current_tab_id = self._window.current_tab_id()
        if current_tab_id is not None:
            self._refresh_items(current_tab_id)

    def _on_clear_items(self, tab_id: int) -> None:
        ok = self._window.confirm("清空列表", "确认清空当前标签页所有条目吗？")
        if not ok:
            return
        self._repository.clear_items(tab_id)
        self._clear_rich_prewarm()
        self._invalidate_items_cache(tab_id)
        self._refresh_items(tab_id)

    def _on_move_items_to_tab(self, item_ids: list[int], target_tab_id: int) -> None:
        if not item_ids:
            self._window.show_error("未选择可移动的条目。")
            return
        tabs = self._repository.list_tabs()
        tab_map = {int(tab.id): tab for tab in tabs}
        target_tab = tab_map.get(int(target_tab_id))
        if target_tab is None:
            self._window.show_error("目标标签不存在。")
            return

        try:
            result = self._repository.move_items_to_tab(item_ids, int(target_tab_id))
        except Exception as exc:
            self._window.show_error(f"移动条目失败：{exc}")
            return
        for item_id in item_ids:
            self._invalidate_rich_cache(int(item_id))
        self._invalidate_items_cache()

        if result.moved_count == 0 and result.already_in_target_count > 0:
            self._window.show_info("已在当前标签页")
        elif result.moved_count == 1:
            self._window.show_info(f"已移动到 {target_tab.name}")
        elif result.moved_count > 1:
            self._window.show_info(f"已移动 {result.moved_count} 条到 {target_tab.name}")

        current_tab_id = self._window.current_tab_id()
        self._refresh_tabs(active_tab_id=current_tab_id)

    def _on_item_activated(self, item_id: int) -> None:
        item = self._repository.get_item(item_id)
        if item is None:
            logger.warning("[Paste] item not found id=%s", item_id)
            return
        logger.info("[Paste] activate id=%s type=%s", item_id, item.content_type)
        hide_window_cb = self._window.hide if self._auto_hide_on_paste else None
        if item.content_type == "image":
            payload = self._repository.get_item_payload(item_id)
            if not payload:
                self._window.show_error("图片数据不存在或已损坏。")
                return
            pasted = self._paste_service.paste_image(
                payload,
                self._pending_focus_target,
                hide_window=hide_window_cb,
            )
        elif item.content_type == "bundle":
            bundle = self._repository.get_bundle_item(item_id)
            if bundle is None:
                self._window.show_error("复合条目数据不存在或已损坏。")
                return
            _, bundle_images = bundle
            pasted = self._paste_service.paste_bundle(
                item.text,
                [img.image_blob for img in bundle_images],
                self._pending_focus_target,
                hide_window=hide_window_cb,
            )
        elif item.content_type in {"raw_snapshot", "special", "files", "html", "url", "text", "rich"}:
            payload = self._repository.get_item_payload_typed(item_id)
            if payload is None:
                self._window.show_error("条目数据不存在或已损坏。")
                return
            item_type = str(payload["content_type"])
            if item_type == "files":
                pasted = self._paste_service.paste_files(
                    list(payload.get("file_paths") or []),
                    self._pending_focus_target,
                    hide_window=hide_window_cb,
                )
            elif item_type == "html":
                pasted = self._paste_service.paste_html(
                    str(payload.get("html_text") or ""),
                    str(payload.get("plain_text") or ""),
                    self._pending_focus_target,
                    hide_window=hide_window_cb,
                )
            elif item_type == "rich":
                segments = self._rich_segments_cache.get(int(item_id))
                if segments is None:
                    segments = self._repository.get_item_rich_segments(item_id)
                    if segments:
                        self._rich_segments_cache[int(item_id)] = segments
                        self._paste_service.prepare_mixed_segments(segments)
                if segments:
                    pasted = self._paste_service.paste_mixed_segments(
                        segments,
                        self._pending_focus_target,
                        hide_window=hide_window_cb,
                    )
                else:
                    pasted = self._paste_service.paste_html(
                        str(payload.get("html_text") or ""),
                        str(payload.get("plain_text") or ""),
                        self._pending_focus_target,
                        hide_window=hide_window_cb,
                    )
            elif item_type in {"special", "raw_snapshot"}:
                parts = list(payload.get("raw_parts") or [])
                if not parts:
                    self._window.show_error("原格式条目数据不存在或已损坏。")
                    return
                pasted = self._paste_service.paste_raw_snapshot(
                    parts,
                    self._pending_focus_target,
                    hide_window=hide_window_cb,
                )
            else:
                pasted = self._paste_service.paste_text(
                    str(payload.get("plain_text") or payload.get("text") or ""),
                    self._pending_focus_target,
                    hide_window=hide_window_cb,
                )
        else:
            pasted = self._paste_service.paste_text(
                item.text,
                self._pending_focus_target,
                hide_window=hide_window_cb,
            )
        if not pasted:
            logger.warning("[Paste] service returned false id=%s type=%s", item_id, item.content_type)
            self._window.show_error("粘贴失败，请重试。")
            return
        logger.info("[Paste] service accepted id=%s type=%s", item_id, item.content_type)
        self._repository.mark_item_used(item_id)
        self._pending_focus_target = None

    def _on_item_paste_text_requested(self, item_id: int) -> None:
        item = self._repository.get_item(item_id)
        if item is None:
            logger.warning("[Paste] plain-text item not found id=%s", item_id)
            return
        text = self._resolve_item_plain_text(item_id, item.plain_text or item.text)
        if not text:
            self._window.show_error("该条目没有可粘贴的文本。")
            return
        hide_window_cb = self._window.hide if self._auto_hide_on_paste else None
        pasted = self._paste_service.paste_text(
            text,
            self._pending_focus_target,
            hide_window=hide_window_cb,
        )
        if not pasted:
            logger.warning("[Paste] plain-text service returned false id=%s", item_id)
            self._window.show_error("粘贴失败，请重试。")
            return
        logger.info("[Paste] plain-text accepted id=%s type=%s", item_id, item.content_type)
        self._repository.mark_item_used(item_id)
        self._pending_focus_target = None

    def _resolve_item_plain_text(self, item_id: int, initial_text: str) -> str:
        text = str(initial_text or "").strip()
        if text:
            return text
        payload = self._repository.get_item_payload_typed(item_id)
        if payload is None:
            return ""
        text = str(payload.get("plain_text") or payload.get("text") or "").strip()
        if text:
            return text
        file_paths = payload.get("file_paths") or []
        text = "\n".join(
            str(path).strip() for path in file_paths if str(path).strip()
        )
        if text:
            return text
        for part in payload.get("raw_parts") or []:
            mime_type = str(
                getattr(part, "mime_type", "")
                or (part.get("mime_type", "") if isinstance(part, dict) else "")
            ).lower()
            if not mime_type.startswith("text/plain"):
                continue
            blob = getattr(part, "payload_blob", None)
            if blob is None and isinstance(part, dict):
                blob = part.get("payload_blob", b"")
            if blob is None:
                blob = b""
            try:
                candidate = bytes(blob).decode("utf-8")
            except UnicodeDecodeError:
                candidate = bytes(blob).decode("utf-8", "replace")
            if candidate.strip():
                return candidate.strip()
        return ""

    def _on_clipboard_parsed_captured(self, parsed: ParsedClipboardItem) -> None:
        if self._maintenance_mode:
            # 数据库整理期间写入会一直等锁，直接丢弃这次抓取
            logger.debug("[Capture] skipped during database maintenance")
            return
        if not self._capture_enabled:
            return
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "[Capture] parsed type=%s formats=%s sizes=%s",
                parsed.item_type,
                parsed.mime_formats,
                [
                    len(bytes(part.get("payload_blob", b"")))
                    for part in (parsed.raw_parts or [])
                ],
            )
        if self._is_redundant_clipboard_capture(parsed):
            logger.debug("[Capture] skip redundant special capture")
            return
        tab_id = self._capture_tab_id
        if tab_id is None:
            tabs = self._repository.list_tabs()
            if not tabs:
                return
            tab_id = tabs[0].id
            self._capture_tab_id = tab_id
            self._repository.set_setting("capture_tab_id", str(tab_id))
            self._window.set_capture_tab(tab_id, self._tab_name(tabs, tab_id))
        inserted, created, deleted_ids = self._repository.insert_parsed_item_ex(tab_id, parsed)
        if inserted is None:
            return
        if not created:
            logger.debug("[Capture] dedupe hit, skip refresh id=%s", getattr(inserted, "id", None))
            return
        self._invalidate_items_cache(tab_id)
        current_tab_id = self._window.current_tab_id()
        if self._search_query:
            self._refresh_items(current_tab_id or tab_id)
            return
        if (
            current_tab_id == tab_id
            and self._window.isVisible()
            and not self._pending_items_refresh
            and self._window.prepend_item(inserted, deleted_ids)
        ):
            self._schedule_rich_prewarm([inserted])
            logger.debug("[Capture] incremental prepend id=%s", inserted.id)
            return
        if current_tab_id == tab_id:
            self._refresh_items(tab_id)

    def _is_redundant_clipboard_capture(self, parsed: ParsedClipboardItem) -> bool:
        """跳过延迟渲染导致的重复抓取。

        截图工具等会先写入图片再二次重写剪贴板，系统会因此多报一次
        “剪贴板变化”，第二次的格式集合是前一次的子集且不含新内容，
        会被解析成“特殊内容”并顶掉真正的条目。仅当本次解析为 special、
        且载荷哈希集合是上一次抓取的子集（3 秒窗口内）时判定为冗余。
        """
        now = time.monotonic()
        current = {
            hashlib.sha256(bytes(part["payload_blob"])).hexdigest()
            for part in (parsed.raw_parts or [])
            if part.get("payload_blob")
        }
        last = getattr(self, "_last_clipboard_capture", None)
        current_formats = {str(fmt) for fmt in (parsed.mime_formats or [])}
        self._last_clipboard_capture = (
            now,
            current,
            parsed.item_type,
            current_formats,
        )
        if parsed.item_type != "special":
            return False
        if last is None or not current:
            return False
        last_time, last_hashes, last_type, _last_formats = last
        age = now - last_time
        subset = bool(last_hashes) and current <= last_hashes
        virtual_file_formats = {
            'application/x-qt-windows-mime;value="FileGroupDescriptorW"',
            'application/x-qt-windows-mime;value="FileContents"',
        }
        if (
            last_type == "image"
            and age <= 3.0
            and virtual_file_formats.issubset(current_formats)
        ):
            logger.debug(
                "[Capture] skip screenshot virtual-file follow-up age=%.3fs",
                age,
            )
            return True
        logger.debug(
            "[Capture] redundant-check type=%s age=%.3fs current=%s last=%s subset=%s",
            parsed.item_type,
            age,
            len(current),
            len(last_hashes),
            subset,
        )
        if age > 3.0 or not last_hashes:
            return False
        return subset

    def _on_hotkey_change_requested(self, raw_hotkey: str) -> None:
        normalized, error = HotkeyService.normalize_hotkey(raw_hotkey)
        if error or not normalized:
            self._window.show_error(f"快捷键无效：{error or '未知错误'}")
            return

        logger.info(
            "[Hotkey] user change requested old=%s new=%s",
            self._hotkey_service.hotkey_text,
            normalized,
        )
        ok, start_error = self._hotkey_service.update_hotkey(normalized)
        if not ok:
            self._window.show_error(
                f"应用快捷键失败：{start_error or '未知错误'}。已回滚到上一个可用快捷键。"
            )
            return

        self._repository.set_setting("hotkey", normalized)
        self._window.set_hotkey_text(normalized)
        self._window.show_info(f"全局快捷键已更新为：{normalized}")

    def _on_hotkey_reset_requested(self) -> None:
        default_value = default_hotkey()
        ok, error = self._hotkey_service.update_hotkey(default_value)
        if not ok:
            self._window.show_error(f"恢复默认快捷键失败：{error or '未知错误'}")
            return
        self._repository.set_setting("hotkey", default_value)
        self._window.set_hotkey_text(default_value)
        self._window.show_info(f"已恢复默认快捷键：{default_value}")

    def _on_capture_tab_change_requested(self, tab_id: int) -> None:
        tabs = self._repository.list_tabs()
        if tab_id not in {tab.id for tab in tabs}:
            self._window.show_error("无效的监听存储标签。")
            return
        self._capture_tab_id = tab_id
        self._repository.set_setting("capture_tab_id", str(tab_id))
        self._window.set_capture_tab(tab_id, self._tab_name(tabs, tab_id))
        self._window.set_capture_tab_max(self._repository.get_tab_capacity(tab_id))
        self._window.show_info(f"监听存储标签已设置为：{self._tab_name(tabs, tab_id)}")

    def _on_settings_save_requested(self, payload) -> None:
        from .ui.settings_dialog import SettingsPayload

        if not isinstance(payload, SettingsPayload):
            return
        messages: list[str] = []
        errors: list[str] = []

        if payload.hotkey and payload.hotkey != self._hotkey_service.hotkey_text:
            normalized, error = HotkeyService.normalize_hotkey(payload.hotkey)
            if error or not normalized:
                errors.append(f"快捷键无效：{error or '未知错误'}（未修改）")
            else:
                ok, start_error = self._hotkey_service.update_hotkey(normalized)
                if ok:
                    self._repository.set_setting("hotkey", normalized)
                    self._window.set_hotkey_text(normalized)
                    messages.append(f"全局快捷键已更新为 {normalized}")
                else:
                    errors.append(
                        f"应用快捷键失败：{start_error or '未知错误'}（已回滚）"
                    )

        if payload.capture_tab_id is not None and payload.capture_tab_id != self._capture_tab_id:
            tabs = self._repository.list_tabs()
            if payload.capture_tab_id in {tab.id for tab in tabs}:
                self._capture_tab_id = payload.capture_tab_id
                self._repository.set_setting("capture_tab_id", str(payload.capture_tab_id))
                self._window.set_capture_tab(
                    payload.capture_tab_id,
                    self._tab_name(tabs, payload.capture_tab_id),
                )
                messages.append(
                    f"监听存储标签已设置为：{self._tab_name(tabs, payload.capture_tab_id)}"
                )
            else:
                errors.append("监听存储标签无效（未修改）")

        if self._capture_tab_id is not None and payload.capture_tab_max > 0:
            old_value = self._repository.get_tab_capacity(self._capture_tab_id)
            safe_value = max(50, min(5000, int(payload.capture_tab_max)))
            if safe_value != old_value:
                self._repository.set_tab_capacity(self._capture_tab_id, safe_value)
                self._save_tab_capacities()
                self._window.set_capture_tab_max(safe_value)
                deleted = self._repository.enforce_tab_capacity_now(self._capture_tab_id)
                if deleted > 0:
                    self._invalidate_items_cache(self._capture_tab_id)
                    self._refresh_items(self._window.current_tab_id())
                    messages.append(
                        f"监听标签条目上限已设为 {safe_value}，删除了 {deleted} 条超出上限的旧条目"
                    )
                else:
                    messages.append(f"监听标签条目上限已设为 {safe_value}")

        if payload.autostart != self._autostart_service.is_enabled():
            error = self._autostart_service.set_enabled(payload.autostart)
            if error:
                errors.append(f"设置开机自启失败：{error}（未修改）")
            else:
                self._window.set_autostart_state(payload.autostart)
                messages.append(
                    "已开启开机自启动" if payload.autostart else "已关闭开机自启动"
                )

        auto_check = bool(payload.auto_check_update)
        if auto_check != self._auto_check_update:
            self._auto_check_update = auto_check
            self._repository.set_setting("auto_check_update", "1" if auto_check else "0")
            self._window.set_auto_check_update(auto_check)
            messages.append(
                "启动时自动检查更新已开启" if auto_check else "启动时自动检查更新已关闭"
            )

        diagnostic_logging = bool(payload.diagnostic_logging)
        if diagnostic_logging != self._diagnostic_logging:
            self._diagnostic_logging = diagnostic_logging
            self._repository.set_setting(
                "diagnostic_logging", "1" if diagnostic_logging else "0"
            )
            set_diagnostic_logging(diagnostic_logging)
            messages.append(
                "诊断日志已开启" if diagnostic_logging else "诊断日志已关闭"
            )

        capture_enabled = bool(getattr(payload, "capture_enabled", True))
        if capture_enabled != self._capture_enabled:
            self._apply_capture_enabled(capture_enabled, notify=False)
            messages.append(
                "已开启剪贴板监听" if capture_enabled else "已暂停剪贴板监听"
            )

        toggle_hotkey = getattr(payload, "capture_toggle_hotkey", "") or ""
        if toggle_hotkey and toggle_hotkey != self._capture_hotkey_service.hotkey_text:
            normalized, error = HotkeyService.normalize_hotkey(toggle_hotkey)
            if error:
                errors.append(f"暂停/恢复快捷键无效：{error}（未修改）")
            else:
                ok, start_error = self._capture_hotkey_service.update_hotkey(normalized)
                if ok:
                    self._capture_toggle_hotkey_text = normalized
                    self._repository.set_setting("capture_toggle_hotkey", normalized)
                    self._window.set_capture_toggle_hotkey_text(normalized)
                    messages.append(f"暂停/恢复快捷键已更新为 {normalized}")
                else:
                    errors.append(
                        f"暂停/恢复快捷键注册失败：{start_error or '未知错误'}（未修改）"
                    )

        always_on_top = bool(getattr(payload, "always_on_top", False))
        if always_on_top != self._always_on_top:
            self._always_on_top = always_on_top
            self._repository.set_setting("always_on_top", "1" if always_on_top else "0")
            self._window.set_always_on_top(always_on_top)
            messages.append(
                "面板已置顶，失焦后不会自动隐藏"
                if always_on_top
                else "面板已恢复为失焦自动隐藏"
            )

        self._on_appearance_change_requested(payload.appearance)

        requested_mode = normalize_theme_mode(payload.theme_mode)
        if requested_mode != normalize_theme_mode(self._repository.get_setting("theme_mode")):
            self._repository.set_setting("theme_mode", requested_mode)
            self._theme_mode = requested_mode
            mode_labels = {
                "follow_system": "跟随系统",
                "light": "浅色",
                "dark": "深色",
            }
            messages.append(f"主题模式已设置为：{mode_labels.get(requested_mode, requested_mode)}")
        self._apply_theme_for_current_mode()

        if payload.note_color != (self._repository.get_setting("note_text_color") or "#1f2937"):
            self._on_note_color_change_requested(payload.note_color)
            messages.append(f"备注文字颜色已更新为 {payload.note_color}")
        note_font_size = self._parse_int_setting("note_font_size") or 13
        if payload.note_font_size != note_font_size:
            self._on_note_font_size_change_requested(payload.note_font_size)
            messages.append(f"备注文字大小已更新为 {payload.note_font_size}px")
        if payload.pinned_color != (self._repository.get_setting("pinned_accent_color") or ""):
            self._on_pinned_color_change_requested(payload.pinned_color)
            messages.append(f"置顶颜色已更新为 {payload.pinned_color}")

        if errors:
            self._window.show_error("\n".join(errors))
        if payload.apply_only:
            self._window.show_settings_apply_result(messages)

    def _on_check_update_requested(self) -> None:
        self._check_for_updates(silent=False)

    def _run_startup_update_check(self) -> None:
        if self._auto_check_update:
            self._check_for_updates(silent=True)

    def _check_for_updates(self, silent: bool) -> None:
        if self._update_check_running or self._update_download_running:
            return
        self._update_check_running = True
        self._update_check_silent = silent
        self._window.set_update_checking(True)
        self._update_service.check_async()

    def _on_update_check_succeeded(self, info: dict) -> None:
        self._update_check_running = False
        self._window.set_update_checking(False)
        info = self._update_service.prepare_update_info(info)
        version = str(info.get("version") or "")
        newer = bool(version) and is_newer(version)
        self._window.notify_update_check_result(version or "未知", newer)
        if newer:
            self._window.show_update_available(info)
        else:
            self._window.clear_update_available()
            if not self._update_check_silent:
                self._window.set_update_status(f"当前已是最新版本 v{version or '未知'}")

    def _on_update_check_failed(self, message: str) -> None:
        self._update_check_running = False
        self._window.set_update_checking(False)
        if self._update_check_silent:
            logger.info("[Update] silent startup check failed: %s", message)
            return
        self._window.set_update_status(
            f"检查更新失败：{message}"
            "（如装有杀毒软件/安全管家，请将 ClipNest 加入信任区后重试）"
        )

    def _on_update_download_requested(
        self, url: str, version: str, size: int, sha256: str
    ) -> None:
        if self._update_download_running:
            return
        self._update_download_running = True
        self._update_service.download_async(url, version, size, sha256)

    def _on_update_download_succeeded(self, zip_path: str, version: str) -> None:
        self._update_download_running = False
        self._update_zip_path = zip_path
        self._window.show_update_ready(zip_path, version)

    def _on_update_download_failed(self, message: str) -> None:
        self._update_download_running = False
        self._window.show_update_error(message)

    def _on_update_install_requested(self, zip_path: str, _version: str) -> None:
        ok, error = self._update_service.apply_update(zip_path or self._update_zip_path)
        if not ok:
            self._window.show_error(f"安装更新失败：{error}")
            return
        from PySide6.QtWidgets import QApplication

        QApplication.quit()

    def _load_tab_capacities(self) -> None:
        raw = self._repository.get_setting("tab_capacity_overrides") or ""
        if not raw.strip():
            return
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for tab_id_text, value in data.items():
            try:
                tab_id = int(tab_id_text)
                max_items = int(value)
            except (TypeError, ValueError):
                continue
            if max_items > 0:
                self._repository.set_tab_capacity(tab_id, max_items)

    def _save_tab_capacities(self) -> None:
        overrides = getattr(self._repository, "_tab_capacity_overrides", {})
        data = {str(tab_id): int(value) for tab_id, value in overrides.items()}
        self._repository.set_setting("tab_capacity_overrides", json.dumps(data))

    def _on_capture_tab_max_change_requested(self, max_items: int) -> None:
        if self._capture_tab_id is None:
            self._window.show_error("当前没有可用的监听存储标签。")
            return
        safe_value = max(50, min(5000, int(max_items)))
        tab_id = self._capture_tab_id
        old_value = self._repository.get_tab_capacity(tab_id)
        self._repository.set_tab_capacity(tab_id, safe_value)
        self._save_tab_capacities()
        self._window.set_capture_tab_max(safe_value)
        deleted = self._repository.enforce_tab_capacity_now(tab_id)
        if deleted > 0:
            self._invalidate_items_cache(tab_id)
            self._refresh_items(self._window.current_tab_id())
            self._window.show_info(
                f"监听标签条目上限已设置为 {safe_value}，删除了 {deleted} 条超出上限的旧条目。"
            )
        elif safe_value != old_value:
            self._window.show_info(f"监听标签条目上限已设置为 {safe_value}。")

    def _on_note_color_change_requested(self, color_hex: str) -> None:
        self._repository.set_setting("note_text_color", color_hex)
        font_size = self._parse_int_setting("note_font_size") or 13
        font_size = max(10, min(28, font_size))
        self._window.set_note_style(color_hex, font_size)

    def _on_pinned_color_change_requested(self, color_hex: str) -> None:
        normalized = self._normalize_hex(color_hex, "#1fb8cb")
        self._repository.set_setting("pinned_accent_color", normalized)
        self._window.set_pinned_style(normalized)
    def _on_note_font_size_change_requested(self, font_size: int) -> None:
        safe_size = max(10, min(28, int(font_size)))
        self._repository.set_setting("note_font_size", str(safe_size))
        color_hex = self._repository.get_setting("note_text_color") or "#1f2937"
        self._window.set_note_style(color_hex, safe_size)

    def _on_export_requested(self) -> None:
        tabs = self._repository.list_tabs()
        if not tabs:
            self._window.show_error("当前没有可导出的标签页。")
            return
        item_counts = {tab.id: self._repository.tab_item_count(tab.id) for tab in tabs}
        selected_tab_ids = self._window.prompt_select_local_tabs_for_export(tabs, item_counts)
        if selected_tab_ids is None:
            return
        export_path = self._window.prompt_export_file_path()
        if not export_path:
            return

        signals = _ExportSignals()
        self._export_signals = signals
        signals.progress.connect(self._on_export_progress)
        signals.finished.connect(self._on_export_finished)
        signals.failed.connect(self._on_export_failed)
        task = _ExportTask(self._repository, selected_tab_ids, export_path, signals)
        self._export_task = task
        self._export_path = export_path
        self._export_started_at = time.monotonic()
        self._window.show_export_progress(task.cancel)
        QThreadPool.globalInstance().start(task)

    def _on_export_progress(self, done: int, total: int) -> None:
        self._window.update_export_progress(
            done, total, getattr(self, "_export_started_at", None)
        )

    def _on_export_finished(self, result) -> None:
        self._export_signals = None
        self._export_task = None
        self._window.close_export_progress()
        self._window.show_info(
            "导出完成：\n"
            f"标签页：{result.tab_count}\n"
            f"条目：{result.item_count}\n"
            f"文件：{result.path}"
        )

    def _on_export_failed(self, message: str) -> None:
        self._export_signals = None
        self._export_task = None
        self._window.close_export_progress()
        if message == "导出已取消。":
            self._window.show_info("导出已取消。")
            return
        self._window.show_error(f"导出失败：{message}")

    def _on_import_requested(self) -> None:
        import_path = self._window.prompt_import_file_path()
        if not import_path:
            return
        try:
            summary = self._repository.inspect_import_package(import_path)
        except Exception as exc:
            self._window.show_error(f"读取导入包失败：{exc}")
            return
        if not summary.tab_summaries:
            self._window.show_error("导入包中没有可导入的标签页。")
            return
        options = [
            (tab.package_tab_id, tab.name, tab.item_count)
            for tab in summary.tab_summaries
        ]
        selected_package_tab_ids = self._window.prompt_select_package_tabs_for_import(options)
        if selected_package_tab_ids is None:
            return
        try:
            result = self._repository.import_tabs(
                import_path,
                selected_package_tab_ids,
                conflict_mode="merge",
            )
        except Exception as exc:
            self._window.show_error(f"导入失败：{exc}")
            return
        self._invalidate_items_cache()
        active_tab_id = self._window.current_tab_id()
        self._refresh_tabs(active_tab_id=active_tab_id)
        self._window.show_info(
            "导入完成：\n"
            f"处理标签：{result.imported_tabs}（新建 {result.created_tabs}，合并 {result.merged_tabs}）\n"
            f"新增条目：{result.imported_items}\n"
            f"跳过重复：{result.skipped_items}\n"
            f"失败：{result.failed_items}"
        )

    def _refresh_tabs(self, active_tab_id: Optional[int] = None) -> None:
        tabs = self._repository.list_tabs()
        if not tabs:
            return
        if self._capture_tab_id not in {tab.id for tab in tabs}:
            self._capture_tab_id = tabs[0].id
            self._repository.set_setting("capture_tab_id", str(self._capture_tab_id))
        if active_tab_id is None:
            active_tab_id = tabs[0].id
        self._repository.set_setting("active_tab_id", str(active_tab_id))
        self._window.set_tabs(tabs, active_tab_id)
        self._window.set_capture_tab(self._capture_tab_id, self._tab_name(tabs, self._capture_tab_id))

    def _refresh_items(self, tab_id: Optional[int]) -> None:
        # 每次刷新都推进代次，让还在后台跑的搜索结果全部过期
        self._search_generation += 1
        generation = self._search_generation
        if not self._window.isVisible():
            self._pending_items_refresh = True
            self._pending_items_refresh_tab = tab_id
            logger.debug(
                "[UI] refresh_items deferred (window hidden) tab_id=%s search_mode=%s",
                tab_id,
                bool(self._search_query),
            )
            return
        logger.debug(
            "[UI] refresh_items enter tab_id=%s search_mode=%s query=%s",
            tab_id,
            bool(self._search_query),
            self._search_query,
        )
        try:
            if self._search_query:
                # 搜索是全表扫描，放进后台线程，打字时界面不再卡住
                query = self._search_query
                tabs = self._repository.list_tabs()
                tab_name_map = {tab.id: tab.name for tab in tabs}
                self._search_started_at = time.perf_counter()
                QThreadPool.globalInstance().start(
                    _SearchTask(
                        self._repository,
                        query,
                        1000,
                        tab_name_map,
                        generation,
                        self._search_signals,
                    )
                )
                logger.debug(
                    "[UI] refresh_items search dispatched gen=%s query=%s",
                    generation,
                    query,
                )
                return
            if tab_id is None:
                self._window.set_items([])
                self._schedule_rich_prewarm([])
                logger.debug("[UI] refresh_items done tab_id=None items=0")
                return
            cached_items = self._items_cache.get(int(tab_id))
            if cached_items is None:
                started = time.perf_counter()
                items = self._repository.list_items(tab_id)
                load_ms = (time.perf_counter() - started) * 1000
                self._items_cache[int(tab_id)] = list(items)
                cache_hit = False
            else:
                items = list(cached_items)
                load_ms = 0.0
                cache_hit = True
            self._window.set_items(items, search_mode=False, tab_name_map=None)
            self._schedule_rich_prewarm(items)
            logger.debug(
                "[Perf] refresh_items tab_id=%s items=%s cache_hit=%s load_ms=%.1f",
                tab_id,
                len(items),
                cache_hit,
                load_ms,
            )
        except Exception:
            logger.exception(
                "[UI] refresh_items failed tab_id=%s search_mode=%s",
                tab_id,
                bool(self._search_query),
            )

    def _on_search_finished(
        self,
        generation: int,
        query: str,
        items: list,
        tab_name_map: dict,
    ) -> None:
        # 代次或关键词对不上，说明期间又刷新/清空过搜索，丢弃过期结果
        if generation != self._search_generation or query != self._search_query:
            logger.debug(
                "[UI] search result dropped gen=%s/%s query=%r/%r",
                generation,
                self._search_generation,
                query,
                self._search_query,
            )
            return
        try:
            self._window.set_items(list(items), search_mode=True, tab_name_map=dict(tab_name_map))
            self._schedule_rich_prewarm(items)
        except Exception:
            logger.exception("[UI] apply search result failed")
            return
        logger.debug(
            "[Perf] search applied items=%s ms=%.1f",
            len(items),
            (time.perf_counter() - self._search_started_at) * 1000,
        )

    def _on_window_shown(self) -> None:
        if self._vacuum_hint_pending:
            self._vacuum_hint_pending = False
            QTimer.singleShot(1500, self._check_database_bloat)
        if not self._pending_items_refresh:
            return
        self._pending_items_refresh = False
        tab_id = self._pending_items_refresh_tab
        self._pending_items_refresh_tab = None
        logger.debug("[UI] window shown, applying deferred refresh tab_id=%s", tab_id)
        self._refresh_items(tab_id)

    def _invalidate_items_cache(self, tab_id: Optional[int] = None) -> None:
        if tab_id is None:
            self._items_cache.clear()
            return
        self._items_cache.pop(int(tab_id), None)

    def _schedule_rich_prewarm(self, items: list) -> None:
        visible_rich_ids = [
            int(item.id)
            for item in items
            if getattr(item, "content_type", "") == "rich"
        ]
        visible_id_set = set(visible_rich_ids)
        for cached_id in list(self._rich_segments_cache.keys()):
            if cached_id not in visible_id_set:
                self._rich_segments_cache.pop(cached_id, None)

        self._rich_prewarm_timer.stop()
        self._rich_prewarm_ids = visible_id_set
        self._rich_prewarm_queue = [
            item_id
            for item_id in visible_rich_ids
            if item_id not in self._rich_segments_cache
        ]
        if self._rich_prewarm_queue:
            self._rich_prewarm_timer.start(120)

    def _prewarm_next_rich_batch(self) -> None:
        batch_size = 2
        processed = 0
        while self._rich_prewarm_queue and processed < batch_size:
            item_id = self._rich_prewarm_queue.pop(0)
            if item_id not in self._rich_prewarm_ids:
                continue
            if item_id in self._rich_segments_cache:
                continue
            try:
                segments = self._repository.get_item_rich_segments(item_id)
                if segments:
                    self._rich_segments_cache[item_id] = segments
                    self._paste_service.prepare_mixed_segments(segments)
            except Exception:
                logger.exception("[Paste] rich prewarm failed item_id=%s", item_id)
            processed += 1
        if self._rich_prewarm_queue:
            self._rich_prewarm_timer.start(120)

    def _invalidate_rich_cache(self, item_id: int) -> None:
        clean_id = int(item_id)
        self._rich_segments_cache.pop(clean_id, None)
        self._rich_prewarm_ids.discard(clean_id)
        self._rich_prewarm_queue = [queued_id for queued_id in self._rich_prewarm_queue if queued_id != clean_id]

    def _clear_rich_prewarm(self) -> None:
        self._rich_prewarm_timer.stop()
        self._rich_segments_cache.clear()
        self._rich_prewarm_queue = []
        self._rich_prewarm_ids.clear()

    @staticmethod
    def _tab_name(tabs, tab_id: Optional[int]) -> str:
        if tab_id is None:
            return "未设置"
        for tab in tabs:
            if tab.id == tab_id:
                return tab.name
        return "未设置"


