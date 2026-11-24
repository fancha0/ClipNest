from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class _FakeRepository:
    def __init__(self, items: dict[int, SimpleNamespace], payloads: dict[int, dict]) -> None:
        self._items = items
        self._payloads = payloads

    def get_item(self, item_id: int):
        return self._items.get(item_id)

    def get_item_payload_typed(self, item_id: int):
        return self._payloads.get(item_id, {})


class DragMimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])

    def _controller(self, items, payloads):
        from clipboard_manager.controller import AppController

        controller = object.__new__(AppController)
        controller._repository = _FakeRepository(items, payloads)
        return controller

    def test_text_item_drag_is_plain_text(self) -> None:
        controller = self._controller(
            {1: SimpleNamespace(content_type="text", plain_text="hello", text="hello")},
            {1: {"plain_text": "hello"}},
        )
        mime = controller._build_item_drag_mime([1])
        self.assertEqual(mime.text(), "hello")

    def test_file_item_drag_has_urls_and_text(self) -> None:
        paths = [r"C:\a.txt", r"C:\b.txt"]
        controller = self._controller(
            {2: SimpleNamespace(content_type="files", plain_text="", text="")},
            {2: {"file_paths": paths}},
        )
        mime = controller._build_item_drag_mime([2])
        self.assertTrue(mime.hasUrls())
        self.assertEqual(
            [os.path.normpath(url.toLocalFile()) for url in mime.urls()],
            [os.path.normpath(path) for path in paths],
        )
        self.assertIn("a.txt", mime.text())

    def test_html_item_drag_preserves_html(self) -> None:
        controller = self._controller(
            {3: SimpleNamespace(content_type="html", plain_text="Hi", text="Hi")},
            {3: {"html_text": "<b>Hi</b>", "plain_text": "Hi"}},
        )
        mime = controller._build_item_drag_mime([3])
        self.assertEqual(mime.html(), "<b>Hi</b>")
        self.assertEqual(mime.text(), "Hi")

    def test_raw_parts_are_forwarded(self) -> None:
        controller = self._controller(
            {4: SimpleNamespace(content_type="raw_snapshot", plain_text="", text="")},
            {
                4: {
                    "raw_parts": [
                        {"mime_type": "text/plain", "payload_blob": b"raw"},
                    ]
                }
            },
        )
        mime = controller._build_item_drag_mime([4])
        self.assertEqual(bytes(mime.data("text/plain")), b"raw")
        self.assertEqual(mime.text(), "raw")


class ExternalDragSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])

    def _window_with_items(self):
        from PySide6.QtWidgets import QApplication, QListWidgetItem

        from clipboard_manager.ui.main_window import (
            ITEM_ID_ROLE,
            ITEM_PINNED_ROLE,
            ITEM_TAB_ID_ROLE,
            ITEM_TEXT_ROLE,
            ITEM_TYPE_ROLE,
            MainWindow,
        )

        app = QApplication.instance() or QApplication([])
        window = MainWindow()
        window.resize(980, 620)
        window.show()
        app.processEvents()

        tab = QListWidgetItem("标签")
        tab.setData(ITEM_ID_ROLE, 1)
        window.tab_list.addItem(tab)
        window.tab_list.setCurrentItem(tab)

        items = []
        for item_id in (1, 2, 3):
            widget = QListWidgetItem(f"条目 {item_id}")
            widget.setData(ITEM_ID_ROLE, item_id)
            widget.setData(ITEM_TYPE_ROLE, "text")
            widget.setData(ITEM_TEXT_ROLE, f"文字 {item_id}")
            widget.setData(ITEM_TAB_ID_ROLE, 1)
            widget.setData(ITEM_PINNED_ROLE, False)
            window.item_list.addItem(widget)
            items.append(widget)
        app.processEvents()
        return window, items

    def test_drag_carries_only_pressed_item(self) -> None:
        from unittest.mock import patch

        from PySide6.QtCore import QMimeData, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication

        from clipboard_manager.ui.main_window import ITEM_ID_ROLE

        app = QApplication.instance() or QApplication([])
        window, items = self._window_with_items()

        # 模拟上一次粘贴留下的高亮：不做任何处理直接拖另一条时，
        # 之前会把两条内容一起写进 MIME。
        items[0].setSelected(True)
        app.processEvents()

        dragged_ids: list[list[int]] = []

        def provider(ids):
            dragged_ids.append(list(ids))
            mime = QMimeData()
            mime.setText(",".join(str(item_id) for item_id in ids))
            return mime

        window.set_item_drag_mime_provider(provider)

        class _FakeDrag:
            captured = None

            def __init__(self, source) -> None:
                self.mime = None

            def setMimeData(self, mime) -> None:
                self.mime = mime
                _FakeDrag.captured = mime

            def setPixmap(self, pixmap) -> None:
                pass

            def exec(self, *args):
                return Qt.DropAction.CopyAction

        rect = window.item_list.visualItemRect(items[1])
        with patch("clipboard_manager.ui.main_window.QDrag", _FakeDrag):
            QTest.mousePress(
                window.item_list.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                rect.center(),
            )
            app.processEvents()

            # 按下即收敛为单选，高亮和拖拽内容都只针对这一条。
            self.assertEqual(
                [int(item.data(ITEM_ID_ROLE)) for item in window.item_list.selectedItems()],
                [2],
            )
            self.assertNotIn("已选", window._title_bar._title_label.text())

            window.item_list.startDrag(Qt.DropAction.CopyAction)
            QTest.mouseRelease(
                window.item_list.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                rect.center(),
            )
            app.processEvents()

        self.assertEqual(dragged_ids, [[2]])
        self.assertEqual(_FakeDrag.captured.text(), "2")
        window.close()
        window.deleteLater()


if __name__ == "__main__":
    unittest.main()