from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class _FakeRepository:
    def __init__(self, snapshots: dict[int, dict]) -> None:
        self._snapshots = dict(snapshots)

    def delete_item_with_snapshot(self, item_id: int):
        return self._snapshots.pop(int(item_id), None)


class DeleteItemsCacheTests(unittest.TestCase):
    def _controller(self, snapshots: dict[int, dict], current_tab_id: int = 1):
        from clipboard_manager.controller import AppController

        controller = object.__new__(AppController)
        controller._repository = _FakeRepository(snapshots)
        controller._rich_segments_cache = {}
        controller._rich_prewarm_ids = set()
        controller._rich_prewarm_queue = []
        controller._deleted_items_stack = []
        controller._items_cache = {1: ["a"], 2: ["b"], 3: ["c"]}
        refreshed: list[int] = []
        messages: list[tuple[str, str]] = []
        controller._refresh_items = refreshed.append
        controller._window = SimpleNamespace(
            current_tab_id=lambda: current_tab_id,
            show_error=lambda message: messages.append(("error", message)),
            show_info=lambda message: messages.append(("info", message)),
        )
        return controller, refreshed, messages

    def test_delete_invalidates_caches_of_cross_tab_selection(self) -> None:
        controller, refreshed, messages = self._controller(
            {
                10: {"item": {"id": 10, "tab_id": 2}},
                11: {"item": {"id": 11, "tab_id": 3}},
            }
        )

        controller._on_delete_items([10, 11])

        # 当前标签页和两个被删除条目所在的标签页都要失效，
        # 否则搜索模式下跨标签页删除后，切回去还能看到旧条目。
        self.assertEqual(controller._items_cache, {})
        self.assertEqual(refreshed, [1])
        self.assertEqual(len(controller._deleted_items_stack), 1)
        self.assertEqual(len(controller._deleted_items_stack[0]), 2)
        self.assertEqual(messages, [("info", "已删除 2 条，按 Ctrl+Z 可撤销。")])

    def test_delete_missing_item_reports_error_without_stack(self) -> None:
        controller, refreshed, messages = self._controller({})

        controller._on_delete_items([99])

        self.assertEqual(controller._deleted_items_stack, [])
        self.assertEqual(refreshed, [])
        self.assertEqual(messages, [("error", "未找到要删除的条目。")])


if __name__ == "__main__":
    unittest.main()
