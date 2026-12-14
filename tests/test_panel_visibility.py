from __future__ import annotations

import ctypes
import os
import sys
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from clipboard_manager.ui.main_window import MainWindow


class _SpySettingsDialog(QDialog):
    """Minimal stand-in for the modal settings dialog (records activations)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.raise_calls = 0
        self.activate_calls = 0

    def raise_(self) -> None:  # noqa: N802 - Qt naming
        self.raise_calls += 1
        super().raise_()

    def activateWindow(self) -> None:  # noqa: N802 - Qt naming
        self.activate_calls += 1
        super().activateWindow()


class PanelVisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        QApplication.instance() or QApplication([])

    def test_panel_is_tool_window(self) -> None:
        window = MainWindow()
        self.assertTrue(bool(window.windowFlags() & Qt.WindowType.Tool))
        window.deleteLater()

    def test_item_list_supports_multi_select_and_undo(self) -> None:
        from PySide6.QtWidgets import QAbstractItemView

        window = MainWindow()
        self.assertEqual(
            window.item_list.selectionMode(),
            QAbstractItemView.SelectionMode.MultiSelection,
        )
        self.assertIsNotNone(window._undo_delete_shortcut)
        self.assertIsNotNone(window._select_all_items_shortcut)
        self.assertIsNotNone(window._delete_selected_items_shortcut)
        self.assertIsNotNone(window._clear_selection_shortcut)
        window.deleteLater()

    def test_selection_title_and_delete_signal(self) -> None:
        from PySide6.QtWidgets import QListWidgetItem

        from clipboard_manager.ui.main_window import ITEM_ID_ROLE

        window = MainWindow()
        emitted: list[list[int]] = []
        window.delete_items_requested.connect(emitted.append)
        for item_id in (1, 2):
            item = QListWidgetItem(str(item_id))
            item.setData(ITEM_ID_ROLE, item_id)
            window.item_list.addItem(item)
        window.item_list.selectAll()
        self.assertIn("已选 2 项", window._title_bar._title_label.text())
        window._delete_selected_items()
        self.assertEqual(emitted, [[1, 2]])
        window.item_list.clearSelection()
        self.assertNotIn("已选", window._title_bar._title_label.text())
        window.deleteLater()

    def test_panel_is_frameless(self) -> None:
        window = MainWindow()
        self.assertTrue(bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint))
        window.deleteLater()

    def test_resize_hit_zone_reaches_visible_glass_edge(self) -> None:
        from PySide6.QtCore import QPoint

        window = MainWindow()
        window.resize(800, 560)
        cases = {
            QPoint(8, 280): Qt.Edge.LeftEdge,
            QPoint(792, 280): Qt.Edge.RightEdge,
            QPoint(400, 8): Qt.Edge.TopEdge,
            QPoint(400, 552): Qt.Edge.BottomEdge,
            QPoint(8, 8): Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
            QPoint(792, 552): Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
            QPoint(400, 280): Qt.Edge(0),
        }
        for point, expected in cases.items():
            with self.subTest(point=point):
                self.assertEqual(window._edge_resize_edges(point), expected)
        window.deleteLater()

    def test_edge_drag_resizes_window(self) -> None:
        from PySide6.QtCore import QEvent, QPoint, QPointF
        from PySide6.QtGui import QMouseEvent

        app = QApplication.instance() or QApplication([])
        window = MainWindow()
        window.resize(800, 560)
        window.show()
        app.processEvents()
        target = window.centralWidget()
        start = window.mapToGlobal(QPoint(window.width() - 4, window.height() // 2))

        def send(event_type, global_pos, button, buttons) -> None:
            local = target.mapFromGlobal(global_pos)
            event = QMouseEvent(
                event_type,
                QPointF(local),
                QPointF(global_pos),
                button,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            app.sendEvent(target, event)
            app.processEvents()

        start_width = window.width()
        send(
            QEvent.Type.MouseButtonPress,
            start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        send(
            QEvent.Type.MouseMove,
            start + QPoint(50, 0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        send(
            QEvent.Type.MouseButtonRelease,
            start + QPoint(50, 0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        self.assertEqual(window.width(), start_width + 50)
        window.hide()
        window.deleteLater()

    def test_tray_theme_menu_actions_and_signal(self) -> None:
        from PySide6.QtWidgets import QMenu

        window = MainWindow()
        menu = QMenu()
        window._add_tray_theme_menu(menu, False)
        self.assertEqual(
            set(window._tray_theme_actions),
            {"follow_system", "light", "dark"},
        )
        window.set_theme_mode("dark")
        self.assertTrue(window._tray_theme_actions["dark"].isChecked())
        self.assertFalse(window._tray_theme_actions["light"].isChecked())
        received: list[str] = []
        window.tray_theme_change_requested.connect(received.append)
        window._tray_theme_actions["light"].trigger()
        self.assertEqual(received, ["light"])
        window.deleteLater()

    def test_manual_resize_geometry_respects_edges_and_minimum(self) -> None:
        from PySide6.QtCore import QPoint, QRect

        window = MainWindow()
        window.setMinimumSize(500, 360)
        window._manual_resize_edges = Qt.Edge.RightEdge | Qt.Edge.BottomEdge
        window._manual_resize_start_geometry = QRect(100, 100, 800, 560)
        grown = window._manual_resize_geometry(QPoint(50, 30))
        self.assertEqual(grown, QRect(100, 100, 850, 590))

        window._manual_resize_edges = Qt.Edge.LeftEdge | Qt.Edge.TopEdge
        clamped = window._manual_resize_geometry(QPoint(1000, 1000))
        self.assertEqual(clamped.width(), 500)
        self.assertEqual(clamped.height(), 360)
        self.assertEqual(clamped.right(), 899)
        self.assertEqual(clamped.bottom(), 659)
        window.deleteLater()

    def test_titlebar_close_hides_to_tray(self) -> None:
        window = MainWindow()
        window.show()
        QApplication.processEvents()
        self.assertTrue(window.isVisible())
        window._title_bar._close_btn.click()
        QApplication.processEvents()
        self.assertFalse(window.isVisible())
        self.assertFalse(window._allow_close)
        self.assertIn("隐藏", window._title_bar._close_btn.toolTip())
        window.deleteLater()

    def test_titlebar_exposes_windows_style_buttons(self) -> None:
        window = MainWindow()
        bar = window._title_bar
        # Standard pin/min/max/close group replaces the old chevron.
        self.assertFalse(bar._pin_btn.isHidden())
        self.assertFalse(bar._minimize_btn.isHidden())
        self.assertFalse(bar._maximize_btn.isHidden())
        self.assertFalse(bar._close_btn.isHidden())
        window.deleteLater()

    def test_titlebar_pin_toggles_always_on_top_and_emits(self) -> None:
        window = MainWindow()
        bar = window._title_bar
        states: list[bool] = []
        window.always_on_top_changed.connect(states.append)
        self.assertFalse(bar._pin_btn.isChecked())
        bar._pin_btn.click()
        self.assertTrue(window.always_on_top())
        self.assertTrue(bar._pin_btn.isChecked())
        bar._pin_btn.click()
        self.assertFalse(window.always_on_top())
        self.assertFalse(bar._pin_btn.isChecked())
        self.assertEqual(states, [True, False])
        window.deleteLater()

    def test_set_always_on_top_syncs_pin_button(self) -> None:
        window = MainWindow()
        window.set_always_on_top(True)
        self.assertTrue(window._title_bar._pin_btn.isChecked())
        window.set_always_on_top(False)
        self.assertFalse(window._title_bar._pin_btn.isChecked())
        window.deleteLater()

    def test_titlebar_minimize_and_maximize_buttons(self) -> None:
        window = MainWindow()
        bar = window._title_bar
        window.showMinimized = mock.MagicMock()
        window.showMaximized = mock.MagicMock()
        window.showNormal = mock.MagicMock()
        window.isMaximized = lambda: False
        bar._minimize_btn.click()
        window.showMinimized.assert_called_once()
        bar._maximize_btn.click()
        window.showMaximized.assert_called_once()
        window.isMaximized = lambda: True
        bar._maximize_btn.click()
        window.showNormal.assert_called_once()
        window.deleteLater()

    def test_hotkey_restores_minimized_panel(self) -> None:
        window = MainWindow()
        window.show()
        window.showMinimized()
        QApplication.processEvents()
        self.assertTrue(
            bool(window.windowState() & Qt.WindowState.WindowMinimized)
        )
        window._force_foreground_windows = mock.MagicMock()
        window.show_for_quick_paste()
        self.assertFalse(
            bool(window.windowState() & Qt.WindowState.WindowMinimized)
        )
        self.assertTrue(window.isVisible())
        window.deleteLater()

    def test_capture_button_state_without_text_width_jump(self) -> None:
        window = MainWindow()
        window.set_capture_enabled(False)
        self.assertEqual(window.capture_toggle_btn.text(), "")
        self.assertTrue(window.capture_toggle_btn.property("paused"))
        self.assertTrue(window.capture_status_dot.property("paused"))
        window.set_capture_enabled(True)
        self.assertEqual(window.capture_toggle_btn.text(), "")
        self.assertFalse(window.capture_toggle_btn.property("paused"))
        self.assertFalse(window.capture_status_dot.property("paused"))
        self.assertEqual(window.capture_toggle_btn.size(), window.add_item_btn.size())
        window.deleteLater()

    def test_toolbar_utility_buttons_share_glass_group(self) -> None:
        window = MainWindow()
        group = window.toolbar_button_group
        self.assertEqual(group.objectName(), "toolbarButtonGroup")
        for button in (
            window.capture_toggle_btn,
            window.add_item_btn,
            window.settings_button,
        ):
            self.assertIs(button.parentWidget(), group)
            self.assertEqual(button.size().width(), button.size().height())
        window.deleteLater()

    def test_should_hide_follows_panel_state(self) -> None:
        window = MainWindow()
        window.show()
        self.assertTrue(window.should_hide_on_hotkey())
        window.hide_panel()
        self.assertFalse(window.should_hide_on_hotkey())
        self.assertFalse(window._panel_visible)
        window.deleteLater()

    def test_hide_panel_bumps_foreground_generation(self) -> None:
        window = MainWindow()
        window.show()
        before = window._foreground_generation
        window.hide_panel()
        self.assertGreater(window._foreground_generation, before)
        window.deleteLater()

    def _armed_window(self) -> MainWindow:
        window = MainWindow()
        window.show()
        window._tray_icon = mock.MagicMock()
        window._tray_icon.isVisible.return_value = True
        window._auto_hide_suspend_count = 0
        window._allow_close = False
        return window

    def _fake_win32(self, window: MainWindow):
        """Patch ctypes.windll and record the SetWindowPos z-order targets."""
        calls: list[int] = []
        fake_user32 = mock.MagicMock()
        fake_user32.SetWindowPos.side_effect = (
            lambda hwnd, insert_after, *args: (calls.append(insert_after), 1)[1]
        )
        fake_user32.GetForegroundWindow.return_value = 0
        fake_user32.GetWindowThreadProcessId.return_value = 0
        fake_kernel32 = mock.MagicMock()
        fake_kernel32.GetCurrentThreadId.return_value = 1
        fake = mock.MagicMock()
        fake.user32 = fake_user32
        fake.kernel32 = fake_kernel32
        window.winId = lambda: 123
        return calls, mock.patch("ctypes.windll", fake)

    def test_watch_hides_when_other_app_foreground(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: False
        window._check_panel_foreground()
        self.assertFalse(window._panel_visible)
        window.deleteLater()

    def test_watch_ignores_self_foreground(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: True
        window._check_panel_foreground()
        self.assertTrue(window._panel_visible)
        window.deleteLater()

    def test_watch_ignores_when_never_focused(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = False
        window._foreground_window_owner_is_self = lambda: False
        window._check_panel_foreground()
        self.assertTrue(window._panel_visible)
        window.deleteLater()

    def test_watch_ignores_unknown_foreground(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: None
        window._check_panel_foreground()
        self.assertTrue(window._panel_visible)
        window.deleteLater()

    def test_toggle_hide_requires_panel_in_front(self) -> None:
        window = MainWindow()
        window.show()
        window.isActiveWindow = lambda: False
        self.assertTrue(window.should_hide_on_hotkey())
        self.assertFalse(window.should_toggle_hide_on_hotkey())
        window.isActiveWindow = lambda: True
        self.assertTrue(window.should_toggle_hide_on_hotkey())
        window.deleteLater()

    def test_watch_reasserts_during_foreground_guard(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: False
        window._force_foreground_windows = mock.MagicMock()
        window._foreground_guard_until = time.monotonic() + 5
        window._check_panel_foreground()
        self.assertTrue(window._panel_visible)
        self.assertEqual(window._foreground_guard_attempts, 1)
        window.deleteLater()

    def test_watch_gives_up_after_guard_attempts(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: False
        window._force_foreground_windows = mock.MagicMock()
        window._foreground_guard_until = time.monotonic() + 5
        window._foreground_guard_attempts = window.FOREGROUND_GUARD_MAX_ATTEMPTS
        window._check_panel_foreground()
        self.assertFalse(window._panel_visible)
        window.deleteLater()

    def test_watch_hides_after_guard_expires(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: False
        window._foreground_guard_until = time.monotonic() - 1
        window._check_panel_foreground()
        self.assertFalse(window._panel_visible)
        window.deleteLater()

    def test_reassert_foreground_clears_pending_flag(self) -> None:
        window = self._armed_window()
        window._panel_had_focus = True
        window._force_foreground_windows = mock.MagicMock()
        window.isActiveWindow = lambda: False
        window._foreground_guard_until = time.monotonic() + 5
        window._foreground_guard_retry_pending = True
        window._reassert_foreground_after_steal()
        self.assertFalse(window._foreground_guard_retry_pending)
        self.assertTrue(window._panel_had_focus)
        window._force_foreground_windows.assert_called_once()
        window.deleteLater()

    def test_pinned_mode_keeps_panel_when_foreground_lost(self) -> None:
        """Pinned mode must not auto-hide; only Esc / paste / titlebar closes."""
        window = self._armed_window()
        window._panel_had_focus = True
        window._foreground_window_owner_is_self = lambda: False
        window._always_on_top = True
        window._check_panel_foreground()
        self.assertTrue(window._panel_visible)
        window._hide_on_deactivate()
        self.assertTrue(window._panel_visible)
        window.deleteLater()

    def test_pinned_mode_hotkey_keeps_panel(self) -> None:
        """Pinned means "stay on the desktop": the hotkey re-asserts it
        instead of hiding it invisibly."""
        window = self._armed_window()
        window._always_on_top = True
        window.isActiveWindow = lambda: True
        self.assertFalse(window.should_toggle_hide_on_hotkey())
        window._always_on_top = False
        self.assertTrue(window.should_toggle_hide_on_hotkey())
        window.deleteLater()

    @unittest.skipUnless(sys.platform == "win32", "Win32 z-order only")
    def test_pinned_force_foreground_keeps_topmost(self) -> None:
        """The topmost -> notopmost trick must not strip the pin."""
        window = MainWindow()
        window._panel_visible = True
        window._always_on_top = True
        calls, patcher = self._fake_win32(window)
        with patcher:
            window._force_foreground_windows()
        self.assertEqual(calls, [-1])  # HWND_TOPMOST only
        self.assertTrue(window._topmost_applied)
        window.deleteLater()

    @unittest.skipUnless(sys.platform == "win32", "Win32 z-order only")
    def test_unpinned_force_foreground_restores_notopmost(self) -> None:
        window = MainWindow()
        window._panel_visible = True
        window._always_on_top = False
        calls, patcher = self._fake_win32(window)
        with patcher:
            window._force_foreground_windows()
        self.assertEqual(calls, [-1, -2])  # topmost, then back to normal
        window.deleteLater()

    @unittest.skipUnless(sys.platform == "win32", "Win32 z-order only")
    def test_apply_topmost_force_bypasses_bookkeeping(self) -> None:
        window = MainWindow()
        window._topmost_applied = True
        calls, patcher = self._fake_win32(window)
        with patcher:
            window._apply_window_topmost(True)
            self.assertEqual(calls, [])
            window._apply_window_topmost(True, force=True)
        self.assertEqual(calls, [-1])
        window.deleteLater()

    def test_guard_window_is_short(self) -> None:
        """A user click must dismiss the panel quickly, so the hold window is
        deliberately short (under a second)."""
        self.assertLessEqual(MainWindow.FOREGROUND_GUARD_MS, 800)
        self.assertLessEqual(MainWindow.FOREGROUND_GUARD_MAX_ATTEMPTS, 4)

    def test_hide_fades_before_window_disappears(self) -> None:
        """Auto-hide should fade the panel out, then hide the window."""
        window = self._armed_window()
        window._can_animate_opacity = lambda: True
        window._panel_visible = True
        window._hide_panel("deactivate")
        self.assertFalse(window._panel_visible)
        self.assertTrue(window.isVisible())
        self.assertTrue(
            window.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        window._on_opacity_animation_finished()
        self.assertFalse(window.isVisible())
        self.assertEqual(window.windowOpacity(), 1.0)
        self.assertFalse(
            window.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        window.deleteLater()

    def test_show_reverses_pending_hide_fade(self) -> None:
        window = self._armed_window()
        window._can_animate_opacity = lambda: True
        window._hide_panel("deactivate")
        self.assertTrue(window._hide_fade_pending)
        window._fade_in_panel(fresh_show=False)
        self.assertFalse(window._hide_fade_pending)
        self.assertFalse(
            window.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        window.deleteLater()

    def test_hide_without_animation_hides_immediately(self) -> None:
        window = self._armed_window()
        window._can_animate_opacity = lambda: False
        window._hide_panel("deactivate")
        self.assertFalse(window.isVisible())
        self.assertEqual(window.windowOpacity(), 1.0)
        window.deleteLater()

    def test_hotkey_raises_open_settings_dialog_instead_of_panel(self) -> None:
        """The modal dialog disables the panel, so the hotkey must bring the
        dialog forward; raising the panel would silently fail."""
        window = self._armed_window()
        window.isActiveWindow = lambda: False
        window._panel_visible = True
        window._force_foreground_windows = mock.MagicMock()
        dialog = _SpySettingsDialog(window)
        dialog.setModal(True)
        dialog.show()
        window._active_settings_dialog = dialog

        window.show_for_quick_paste()

        self.assertEqual(dialog.raise_calls, 1)
        self.assertEqual(dialog.activate_calls, 1)
        window._force_foreground_windows.assert_called_once_with(target=dialog)
        # The panel state is untouched: it stays visible but is not re-shown.
        self.assertTrue(window._panel_visible)
        self.assertTrue(window.isVisible())
        window._always_on_top = True
        self.assertFalse(window.should_toggle_hide_on_hotkey())
        dialog.close()
        window.deleteLater()

    def test_hotkey_shows_panel_when_no_settings_dialog_is_open(self) -> None:
        window = MainWindow()
        window.show()
        window._force_foreground_windows = mock.MagicMock()
        window._active_settings_dialog = None

        window.show_for_quick_paste()

        self.assertTrue(window._panel_visible)
        self.assertTrue(window.isVisible())
        window.deleteLater()


if __name__ == "__main__":
    unittest.main()
