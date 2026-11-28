from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _make_item(**overrides) -> object:
    from clipboard_manager.models import ClipItem

    now = datetime.now(timezone.utc).isoformat()
    values = dict(
        id=1,
        tab_id=1,
        sort_order=0,
        content_type="text",
        text="",
        mime_type=None,
        width=None,
        height=None,
        content_hash="hash",
        created_at=now,
        last_used_at=now,
        use_count=0,
        display_text="",
        plain_text="",
    )
    values.update(overrides)
    return ClipItem(**values)


class PreviewCardTests(unittest.TestCase):
    def test_text_preview_is_bounded(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        text = "\n".join(f"第 {index} 行内容" for index in range(12))
        card = build_preview_card(
            _make_item(
                display_text=text,
                plain_text=text,
                source_app="chrome.exe",
            )
        )
        self.assertLessEqual(len(card.body_text.splitlines()), 6)
        self.assertTrue(card.body_text.endswith("…"))
        self.assertEqual(card.type_label, "文本")
        self.assertIn("来自 chrome.exe", card.meta_text)

    def test_long_single_line_preview_is_truncated(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        text = "字" * 600
        card = build_preview_card(_make_item(display_text=text, plain_text=text))
        self.assertLessEqual(len(card.body_text), 261)
        self.assertTrue(card.body_text.endswith("…"))

    def test_image_card_keeps_thumbnail_and_dimensions(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        card = build_preview_card(
            _make_item(
                content_type="image",
                width=1001,
                height=999,
                thumb_blob=b"png-bytes",
            )
        )
        self.assertEqual(card.image_blob, b"png-bytes")
        self.assertIn("1001 × 999", card.meta_text)
        self.assertEqual(card.body_text, "")

    def test_files_card_lists_bounded_names(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        paths = [rf"C:\tmp\file-{index}.txt" for index in range(7)]
        card = build_preview_card(
            _make_item(
                content_type="files",
                file_paths=paths,
                source_app="explorer.exe",
            )
        )
        self.assertEqual(len(card.body_text.splitlines()), 5)
        self.assertIn("file-0.txt", card.body_text)
        self.assertIn("还有 3 个文件", card.body_text)
        self.assertIn("7 个文件", card.meta_text)

    def test_special_card_lists_formats(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        card = build_preview_card(
            _make_item(
                content_type="special",
                mime_formats=["text/html", "text/plain", "image/png"],
            )
        )
        self.assertEqual(len(card.body_text.splitlines()), 3)
        self.assertIn("text/html", card.body_text)
        self.assertIn("3 种格式", card.meta_text)

    def test_note_is_shown_separately(self) -> None:
        from clipboard_manager.ui.item_presenter import build_preview_card

        card = build_preview_card(
            _make_item(note="重要备注", display_text="正文", plain_text="正文")
        )
        self.assertEqual(card.note_text, "重要备注")
        self.assertEqual(card.body_text, "正文")


class PreviewPopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])

    def test_popup_renders_card(self) -> None:
        from PySide6.QtCore import QRect

        from clipboard_manager.ui.item_presenter import build_preview_card
        from clipboard_manager.ui.item_preview import ItemPreviewPopup

        card = build_preview_card(
            _make_item(
                display_text="预览内容",
                plain_text="预览内容",
                source_app="chrome.exe",
                note="备注内容",
            )
        )
        popup = ItemPreviewPopup()
        popup.show_card(card, QRect(100, 100, 320, 76))
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._body_label.text(), "预览内容")
        self.assertEqual(popup._type_label.text(), "文本")
        self.assertFalse(popup._image_label.isVisible())
        self.assertIn("chrome.exe", popup._meta_label.text())
        popup.hide()
        popup.deleteLater()

    def test_reveal_animation_and_meta_divider(self) -> None:
        from PySide6.QtCore import QAbstractAnimation, QRect

        from clipboard_manager.ui.item_presenter import PreviewCard
        from clipboard_manager.ui.item_preview import ItemPreviewPopup

        popup = ItemPreviewPopup()
        self.assertEqual(popup._reveal_group.animationCount(), 2)

        with_meta = PreviewCard(
            type_label="文本",
            time_text="刚刚",
            note_text="",
            body_text="正文",
            meta_text="来自 chrome.exe",
        )
        popup.show_card(with_meta, QRect(100, 100, 320, 76))
        self.assertEqual(
            popup._reveal_group.state(),
            QAbstractAnimation.State.Running,
        )
        self.assertTrue(popup._divider.isVisible())

        without_meta = PreviewCard(
            type_label="文本",
            time_text="刚刚",
            note_text="",
            body_text="正文",
            meta_text="",
        )
        popup.show_card(without_meta, QRect(100, 100, 320, 76))
        self.assertFalse(popup._divider.isVisible())
        popup.hide()
        popup.deleteLater()

    def test_list_schedules_and_hides_preview(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QListWidgetItem

        from clipboard_manager.ui.item_presenter import build_preview_card
        from clipboard_manager.ui.main_window import (
            ITEM_ID_ROLE,
            ITEM_PINNED_ROLE,
            ITEM_TAB_ID_ROLE,
            ITEM_TEXT_ROLE,
            ITEM_TYPE_ROLE,
            ReorderableItemListWidget,
        )

        app = QApplication.instance() or QApplication([])
        widget = ReorderableItemListWidget()
        widget.resize(420, 320)
        widget.show()
        item = QListWidgetItem("条目")
        item.setData(ITEM_ID_ROLE, 9)
        item.setData(ITEM_TYPE_ROLE, "text")
        item.setData(ITEM_TEXT_ROLE, "条目正文")
        item.setData(ITEM_TAB_ID_ROLE, 1)
        item.setData(ITEM_PINNED_ROLE, False)
        widget.addItem(item)
        app.processEvents()

        card = build_preview_card(
            _make_item(id=9, display_text="条目正文", plain_text="条目正文")
        )
        widget.set_preview_provider(lambda item_id: card if item_id == 9 else None)
        rect = widget.visualItemRect(item)
        widget._schedule_preview(rect.center())
        self.assertEqual(widget._preview_item_id, 9)
        widget._show_scheduled_preview()
        self.assertIsNotNone(widget._preview_popup)
        self.assertTrue(widget._preview_popup.isVisible())
        widget._hide_preview_and_reset()
        self.assertFalse(widget._preview_popup.isVisible())
        self.assertIsNone(widget._preview_item_id)
        widget.close()
        widget.deleteLater()


if __name__ == "__main__":
    unittest.main()