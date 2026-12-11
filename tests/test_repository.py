from __future__ import annotations

import json
import unittest
from pathlib import Path
import uuid
import zipfile

from clipboard_manager.models import ParsedClipboardItem
from clipboard_manager.repository import ClipRepository


def _tab_ids(repo: ClipRepository) -> list[int]:
    return [tab.id for tab in repo.list_tabs()]


class ClipRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        base_dir = Path(__file__).resolve().parent / ".tmp"
        base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = base_dir / f"repo_{uuid.uuid4().hex}.db"
        self._repos: list[ClipRepository] = []

    def _make_repo(self, db_path: Path, **kwargs) -> ClipRepository:
        repo = ClipRepository(db_path, **kwargs)
        self._repos.append(repo)
        return repo

    def tearDown(self) -> None:
        for repo in self._repos:
            repo.close()
        for suffix in ("", "-wal", "-shm"):
            Path(f"{self.db_path}{suffix}").unlink(missing_ok=True)

    def test_stats_counts_items_and_images(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "one")
        repo.upsert_text_item(tab_id, "two")
        stats = repo.stats()
        self.assertGreaterEqual(stats["tabs"], 1)
        self.assertEqual(stats["items"], 2)
        self.assertGreaterEqual(stats["db_bytes"], 0)

    def test_file_layout_reports_page_budget(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        repo.upsert_text_item(_tab_ids(repo)[0], "layout")
        layout = repo.file_layout()
        self.assertGreater(layout["page_size"], 0)
        self.assertGreater(layout["page_count"], 0)
        self.assertGreaterEqual(layout["free_pages"], 0)
        self.assertLessEqual(layout["free_pages"], layout["page_count"])
        self.assertEqual(
            layout["total_bytes"], layout["page_size"] * layout["page_count"]
        )
        self.assertEqual(
            layout["total_bytes"], layout["used_bytes"] + layout["free_bytes"]
        )

    def test_incremental_vacuum_reclaims_free_pages(self) -> None:
        import sqlite3

        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            conn.execute("CREATE TABLE reclaim_test(payload BLOB)")
            conn.execute("INSERT INTO reclaim_test VALUES (zeroblob(262144))")
            conn.commit()
            conn.execute("DELETE FROM reclaim_test")
            conn.commit()
            before = conn.execute("PRAGMA freelist_count").fetchone()[0]
            self.assertGreater(before, 0)
            ClipRepository._reclaim_free_pages(conn)
            after = conn.execute("PRAGMA freelist_count").fetchone()[0]
            self.assertLess(after, before)
        finally:
            conn.close()

    def test_clear_all_items_keeps_tabs(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_ids = _tab_ids(repo)
        repo.upsert_text_item(tab_ids[0], "keep-tab")
        repo.clear_all_items()
        self.assertEqual(repo.stats()["items"], 0)
        self.assertEqual(len(_tab_ids(repo)), len(tab_ids))

    def test_dedupe_within_same_tab(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]

        first = repo.upsert_text_item(tab_id, "hello world")
        second = repo.upsert_text_item(tab_id, "hello world")

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(repo.list_items(tab_id)), 1)

    def test_cross_tab_allows_duplicate_text(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_ids = _tab_ids(repo)
        first_tab = tab_ids[0]
        second_tab = tab_ids[1]

        one = repo.upsert_text_item(first_tab, "same-content")
        two = repo.upsert_text_item(second_tab, "same-content")

        self.assertIsNotNone(one)
        self.assertIsNotNone(two)
        self.assertNotEqual(one.id, two.id)
        self.assertEqual(len(repo.list_items(first_tab)), 1)
        self.assertEqual(len(repo.list_items(second_tab)), 1)

    def test_capacity_evicts_oldest(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=3)
        tab_id = _tab_ids(repo)[0]

        repo.upsert_text_item(tab_id, "1")
        repo.upsert_text_item(tab_id, "2")
        repo.upsert_text_item(tab_id, "3")
        repo.upsert_text_item(tab_id, "4")

        texts = [item.text for item in repo.list_items(tab_id)]
        self.assertEqual(texts, ["4", "3", "2"])

    def test_capacity_skip_pinned_when_evicting(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=3)
        tab_id = _tab_ids(repo)[0]

        pinned_item = repo.upsert_text_item(tab_id, "old-pinned")
        self.assertIsNotNone(pinned_item)
        repo.set_item_pinned(pinned_item.id, True)

        repo.upsert_text_item(tab_id, "2")
        repo.upsert_text_item(tab_id, "3")
        repo.upsert_text_item(tab_id, "4")

        items = repo.list_items(tab_id)
        texts = [item.text for item in items]
        self.assertIn("old-pinned", texts)
        self.assertEqual(len(items), 3)
        self.assertTrue(items[0].pinned)

    def test_per_tab_capacity_override(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=3)
        tab_ids = _tab_ids(repo)
        capture_tab = tab_ids[0]
        other_tab = tab_ids[1]

        repo.set_tab_capacity(capture_tab, 5)
        self.assertEqual(repo.get_tab_capacity(capture_tab), 5)
        self.assertEqual(repo.get_tab_capacity(other_tab), 3)

        for i in range(6):
            repo.upsert_text_item(capture_tab, f"capture-{i}")
        self.assertEqual(len(repo.list_items(capture_tab)), 5)

        for i in range(4):
            repo.upsert_text_item(other_tab, f"other-{i}")
        self.assertEqual(len(repo.list_items(other_tab)), 3)

        repo.set_tab_capacity(capture_tab, None)
        self.assertEqual(repo.get_tab_capacity(capture_tab), 3)

    def test_enforce_tab_capacity_now_trims_and_returns_count(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]

        for i in range(8):
            repo.upsert_text_item(tab_id, f"item-{i}")
        self.assertEqual(repo.tab_item_count(tab_id), 8)

        repo.set_tab_capacity(tab_id, 5)
        deleted = repo.enforce_tab_capacity_now(tab_id)
        self.assertEqual(deleted, 3)
        self.assertEqual(repo.tab_item_count(tab_id), 5)

        texts = [item.text for item in repo.list_items(tab_id)]
        self.assertNotIn("item-0", texts)
        self.assertNotIn("item-1", texts)
        self.assertNotIn("item-2", texts)
        self.assertIn("item-7", texts)

    def test_delete_tab_cascades_items(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        target_tab = _tab_ids(repo)[0]

        repo.upsert_text_item(target_tab, "to-be-deleted")
        self.assertEqual(repo.tab_item_count(target_tab), 1)

        repo.delete_tab(target_tab)
        self.assertTrue(all(tab.id != target_tab for tab in repo.list_tabs()))

    def test_reorder_tabs_persists_new_order(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        original_ids = _tab_ids(repo)
        new_order = list(reversed(original_ids))

        repo.reorder_tabs(new_order)
        tabs = repo.list_tabs()

        self.assertEqual([tab.id for tab in tabs], new_order)
        self.assertEqual([tab.sort_order for tab in tabs], list(range(len(new_order))))

    def test_reorder_tabs_rejects_missing_id_without_mutation(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        original_ids = _tab_ids(repo)

        with self.assertRaises(ValueError):
            repo.reorder_tabs(original_ids[:-1])

        self.assertEqual(_tab_ids(repo), original_ids)

    def test_reorder_tabs_rejects_duplicate_or_unknown_id(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        original_ids = _tab_ids(repo)
        duplicate_order = list(original_ids)
        duplicate_order[-1] = duplicate_order[0]

        with self.assertRaises(ValueError):
            repo.reorder_tabs(duplicate_order)
        self.assertEqual(_tab_ids(repo), original_ids)

        unknown_order = list(original_ids)
        unknown_order[-1] = 99999999
        with self.assertRaises(ValueError):
            repo.reorder_tabs(unknown_order)
        self.assertEqual(_tab_ids(repo), original_ids)

    def test_reorder_items_persists_new_order(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        first = repo.upsert_text_item(tab_id, "A")
        second = repo.upsert_text_item(tab_id, "B")
        third = repo.upsert_text_item(tab_id, "C")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        assert first is not None and second is not None and third is not None

        original_order = [item.id for item in repo.list_items(tab_id)]
        self.assertEqual(original_order, [third.id, second.id, first.id])

        new_order = [second.id, first.id, third.id]
        repo.reorder_items(tab_id, new_order)
        reloaded = [item.id for item in repo.list_items(tab_id)]
        self.assertEqual(reloaded, new_order)
        self.assertEqual(
            [item.sort_order for item in repo.list_items(tab_id)],
            list(range(len(new_order))),
        )

    def test_reorder_items_rejects_invalid_order_without_mutation(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_ids = _tab_ids(repo)
        tab_a, tab_b = tab_ids[0], tab_ids[1]
        a1 = repo.upsert_text_item(tab_a, "A1")
        a2 = repo.upsert_text_item(tab_a, "A2")
        b1 = repo.upsert_text_item(tab_b, "B1")
        self.assertIsNotNone(a1)
        self.assertIsNotNone(a2)
        self.assertIsNotNone(b1)
        assert a1 is not None and a2 is not None and b1 is not None

        original_order = [item.id for item in repo.list_items(tab_a)]
        with self.assertRaises(ValueError):
            repo.reorder_items(tab_a, [a1.id, a1.id])
        self.assertEqual([item.id for item in repo.list_items(tab_a)], original_order)

        with self.assertRaises(ValueError):
            repo.reorder_items(tab_a, [a1.id])
        self.assertEqual([item.id for item in repo.list_items(tab_a)], original_order)

        with self.assertRaises(ValueError):
            repo.reorder_items(tab_a, [a1.id, b1.id])
        self.assertEqual([item.id for item in repo.list_items(tab_a)], original_order)

    def test_new_item_stays_on_top_after_manual_reorder(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        one = repo.upsert_text_item(tab_id, "one")
        two = repo.upsert_text_item(tab_id, "two")
        three = repo.upsert_text_item(tab_id, "three")
        self.assertIsNotNone(one)
        self.assertIsNotNone(two)
        self.assertIsNotNone(three)
        assert one is not None and two is not None and three is not None

        repo.reorder_items(tab_id, [one.id, two.id, three.id])
        newest = repo.upsert_text_item(tab_id, "new-top")
        self.assertIsNotNone(newest)
        assert newest is not None
        items = repo.list_items(tab_id)
        self.assertEqual(items[0].id, newest.id)

    def test_pinned_item_stays_above_new_regular_item(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        pinned = repo.upsert_text_item(tab_id, "pinned")
        regular = repo.upsert_text_item(tab_id, "regular")
        self.assertIsNotNone(pinned)
        self.assertIsNotNone(regular)
        assert pinned is not None and regular is not None

        repo.set_item_pinned(pinned.id, True)
        newest = repo.upsert_text_item(tab_id, "new regular")
        self.assertIsNotNone(newest)

        items = repo.list_items(tab_id)
        self.assertEqual(items[0].id, pinned.id)
        self.assertTrue(items[0].pinned)
        self.assertEqual(items[1].id, newest.id)

    def test_unpin_item_returns_to_regular_sorting(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        older = repo.upsert_text_item(tab_id, "older")
        pinned = repo.upsert_text_item(tab_id, "pinned")
        newer = repo.upsert_text_item(tab_id, "newer")
        self.assertIsNotNone(older)
        self.assertIsNotNone(pinned)
        self.assertIsNotNone(newer)
        assert older is not None and pinned is not None and newer is not None

        repo.set_item_pinned(pinned.id, True)
        self.assertEqual(repo.list_items(tab_id)[0].id, pinned.id)
        repo.set_item_pinned(pinned.id, False)

        items = repo.list_items(tab_id)
        self.assertFalse(next(item for item in items if item.id == pinned.id).pinned)
        self.assertEqual(items[0].id, newer.id)

    def test_multiple_pinned_items_keep_sort_order_before_regular_items(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        first = repo.upsert_text_item(tab_id, "first")
        second = repo.upsert_text_item(tab_id, "second")
        third = repo.upsert_text_item(tab_id, "third")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        assert first is not None and second is not None and third is not None

        repo.set_item_pinned(first.id, True)
        repo.set_item_pinned(second.id, True)
        repo.reorder_items(tab_id, [second.id, third.id, first.id])

        items = repo.list_items(tab_id)
        self.assertEqual([item.id for item in items], [second.id, first.id, third.id])
        self.assertEqual([item.pinned for item in items], [True, True, False])

    def test_editing_mixed_item_preserves_pinned_state(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.create_mixed_item(
            tab_id,
            [
                {"type": "text", "content": "old"},
                {"type": "image", "image_blob": b"img", "mime_type": "image/png", "width": 1, "height": 1},
            ],
        )
        repo.set_item_pinned(item.id, True)

        edited = repo.update_item_mixed(
            item.id,
            [
                {"type": "text", "content": "new"},
                {"type": "image", "image_blob": b"img2", "mime_type": "image/png", "width": 1, "height": 1},
            ],
        )

        self.assertTrue(edited.pinned)
        self.assertTrue(repo.get_item(item.id).pinned)

    def test_move_items_to_other_tab_persists(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_a, tab_b = _tab_ids(repo)[:2]
        item = repo.upsert_text_item(tab_a, "move-me")
        self.assertIsNotNone(item)
        assert item is not None

        result = repo.move_items_to_tab([item.id], tab_b)
        self.assertEqual(result.moved_count, 1)
        self.assertEqual(result.already_in_target_count, 0)
        self.assertEqual(len(repo.list_items(tab_a)), 0)
        moved_items = repo.list_items(tab_b)
        self.assertTrue(any(it.id == item.id for it in moved_items))

    def test_move_items_to_same_tab_only_counts_already(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_a = _tab_ids(repo)[0]
        item = repo.upsert_text_item(tab_a, "same-tab")
        self.assertIsNotNone(item)
        assert item is not None

        result = repo.move_items_to_tab([item.id], tab_a)
        self.assertEqual(result.moved_count, 0)
        self.assertEqual(result.already_in_target_count, 1)
        self.assertEqual(len(repo.list_items(tab_a)), 1)

    def test_move_items_rejects_unknown_target_tab(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_a = _tab_ids(repo)[0]
        item = repo.upsert_text_item(tab_a, "unknown-target")
        self.assertIsNotNone(item)
        assert item is not None

        with self.assertRaises(ValueError):
            repo.move_items_to_tab([item.id], 99999999)

    def test_move_items_handles_content_hash_conflict_without_loss(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_a, tab_b = _tab_ids(repo)[:2]
        source_item = repo.upsert_text_item(tab_a, "dup-content")
        target_item = repo.upsert_text_item(tab_b, "dup-content")
        self.assertIsNotNone(source_item)
        self.assertIsNotNone(target_item)
        assert source_item is not None and target_item is not None

        result = repo.move_items_to_tab([source_item.id], tab_b)
        self.assertEqual(result.moved_count, 1)
        items_in_target = repo.list_items(tab_b)
        self.assertEqual(len(items_in_target), 2)
        moved = next(it for it in items_in_target if it.id == source_item.id)
        self.assertTrue(moved.content_hash.startswith(target_item.content_hash))

    def test_export_tabs_and_inspect_import_package(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "导出测试文本")
        repo.upsert_image_item(tab_id, b"fake-image-bytes", "image/png", 16, 16)

        pkg_path = self.db_path.with_suffix(".fluxpkg")
        result = repo.export_tabs([tab_id], str(pkg_path))
        self.assertTrue(pkg_path.exists())
        self.assertEqual(result.tab_count, 1)
        self.assertGreaterEqual(result.item_count, 2)

        with zipfile.ZipFile(pkg_path, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        self.assertEqual(manifest.get("format"), "clipnest-package")

        summary = repo.inspect_import_package(str(pkg_path))
        self.assertEqual(summary.version, ClipRepository.PACKAGE_VERSION)
        self.assertEqual(len(summary.tab_summaries), 1)
        self.assertEqual(summary.tab_summaries[0].item_count, result.item_count)

        pkg_path.unlink(missing_ok=True)

    def test_export_progress_callback_reports_progress(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "进度回调一")
        repo.upsert_text_item(tab_id, "进度回调二")
        repo.upsert_image_item(tab_id, b"progress-image", "image/png", 8, 8)

        calls: list[tuple[int, int]] = []
        pkg_path = self.db_path.with_suffix(".fluxpkg")
        result = repo.export_tabs(
            [tab_id],
            str(pkg_path),
            progress_callback=lambda done, total: calls.append((done, total)),
        )
        self.assertEqual(len(calls), result.item_count)
        self.assertEqual(calls[-1], (result.item_count, result.item_count))
        self.assertTrue(all(done <= total for done, total in calls))
        pkg_path.unlink(missing_ok=True)

    def test_cancelled_export_preserves_existing_package(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "cancel export")
        pkg_path = self.db_path.with_suffix(".fluxpkg")
        pkg_path.write_bytes(b"previous package")

        with self.assertRaisesRegex(InterruptedError, "导出已取消"):
            repo.export_tabs([tab_id], str(pkg_path), progress_callback=lambda *_: False)

        self.assertEqual(pkg_path.read_bytes(), b"previous package")
        self.assertEqual(list(pkg_path.parent.glob(f".{pkg_path.name}.*.tmp")), [])

    def test_export_stores_binaries_without_compression(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_image_item(tab_id, b"stored-image-payload", "image/png", 8, 8)

        pkg_path = self.db_path.with_suffix(".fluxpkg")
        repo.export_tabs([tab_id], str(pkg_path))

        with zipfile.ZipFile(pkg_path, "r") as zf:
            infos = {info.filename: info for info in zf.infolist()}
        binary_infos = [
            info for name, info in infos.items() if name.startswith("binaries/")
        ]
        self.assertTrue(binary_infos)
        for info in binary_infos:
            self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        self.assertEqual(infos["manifest.json"].compress_type, zipfile.ZIP_DEFLATED)
        pkg_path.unlink(missing_ok=True)

    def test_import_tabs_merge_same_name_and_dedupe(self) -> None:
        source_repo = self._make_repo(self.db_path, max_items_per_tab=500)
        source_tab_id = _tab_ids(source_repo)[0]
        source_tab_name = source_repo.list_tabs()[0].name
        source_repo.upsert_text_item(source_tab_id, "同名合并文本")
        source_repo.upsert_image_item(source_tab_id, b"img-import-1", "image/png", 32, 32)
        pkg_path = self.db_path.with_suffix(".fluxpkg")
        source_repo.export_tabs([source_tab_id], str(pkg_path))

        target_db_path = self.db_path.with_name(f"repo_target_{uuid.uuid4().hex}.db")
        target_repo = self._make_repo(target_db_path, max_items_per_tab=500)
        target_tab_id = next(tab.id for tab in target_repo.list_tabs() if tab.name == source_tab_name)
        baseline_count = len(target_repo.list_items(target_tab_id))

        summary = target_repo.inspect_import_package(str(pkg_path))
        selected_ids = [summary.tab_summaries[0].package_tab_id]
        first = target_repo.import_tabs(str(pkg_path), selected_ids, conflict_mode="merge")
        after_first = len(target_repo.list_items(target_tab_id))
        self.assertGreaterEqual(first.imported_items, 2)
        self.assertEqual(after_first, baseline_count + first.imported_items)

        second = target_repo.import_tabs(str(pkg_path), selected_ids, conflict_mode="merge")
        after_second = len(target_repo.list_items(target_tab_id))
        self.assertEqual(after_second, after_first)
        self.assertGreaterEqual(second.skipped_items, 2)

        source_repo.close()
        target_repo.close()
        pkg_path.unlink(missing_ok=True)
        target_db_path.unlink(missing_ok=True)

    def test_legacy_package_format_still_imports(self) -> None:
        source_repo = self._make_repo(self.db_path, max_items_per_tab=500)
        source_tab_id = _tab_ids(source_repo)[0]
        source_repo.upsert_text_item(source_tab_id, "旧格式导入兼容")
        pkg_path = self.db_path.with_suffix(".fluxpkg")
        legacy_pkg_path = self.db_path.with_name(f"{self.db_path.stem}_legacy.fluxpkg")
        source_repo.export_tabs([source_tab_id], str(pkg_path))

        with zipfile.ZipFile(pkg_path, "r") as source_zf:
            entries = [(info.filename, source_zf.read(info.filename)) for info in source_zf.infolist()]
        manifest = json.loads(dict(entries)["manifest.json"].decode("utf-8"))
        manifest["format"] = "fluxclip-package"
        with zipfile.ZipFile(legacy_pkg_path, "w", compression=zipfile.ZIP_DEFLATED) as legacy_zf:
            for name, data in entries:
                if name == "manifest.json":
                    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
                legacy_zf.writestr(name, data)

        summary = source_repo.inspect_import_package(str(legacy_pkg_path))
        self.assertEqual(summary.version, ClipRepository.PACKAGE_VERSION)
        self.assertEqual(len(summary.tab_summaries), 1)

        pkg_path.unlink(missing_ok=True)
        legacy_pkg_path.unlink(missing_ok=True)

    def test_image_dedupe_within_same_tab(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        image_payload = b"fake-png-image-data-123"

        first = repo.upsert_image_item(tab_id, image_payload, "image/png", 32, 32)
        second = repo.upsert_image_item(tab_id, image_payload, "image/png", 32, 32)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(first.content_type, "image")
        self.assertEqual(len(repo.list_items(tab_id)), 1)

    def test_image_and_text_recorded_together(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        image_payload = b"fake-png-image-data-456"

        img_item = repo.upsert_image_item(tab_id, image_payload, "image/png", 64, 64)
        txt_item = repo.upsert_text_item(tab_id, "https://example.com/image.png")

        self.assertIsNotNone(img_item)
        self.assertIsNotNone(txt_item)
        self.assertNotEqual(img_item.id, txt_item.id)
        item_types = {it.content_type for it in repo.list_items(tab_id)}
        self.assertIn("image", item_types)
        self.assertIn("text", item_types)

    def test_get_item_payload_for_image(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        image_payload = b"fake-png-image-data-789"

        item = repo.upsert_image_item(tab_id, image_payload, "image/png", 128, 72)
        self.assertIsNotNone(item)
        payload = repo.get_item_payload(item.id)
        self.assertEqual(payload, image_payload)

    def test_update_text_item_to_image(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        text_item = repo.upsert_text_item(tab_id, "old text")
        self.assertIsNotNone(text_item)

        payload = b"fake-png-image-data-999"
        updated = repo.update_item_image(text_item.id, payload, "image/png", 40, 20)
        self.assertEqual(updated.content_type, "image")
        self.assertEqual(repo.get_item_payload(updated.id), payload)

    def test_create_and_read_bundle_item(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        images = [
            {"image_blob": b"img-a", "mime_type": "image/png", "width": 10, "height": 20},
            {"image_blob": b"img-b", "mime_type": "image/png", "width": 30, "height": 40},
        ]
        item = repo.create_bundle_item(tab_id, "bundle-text", images)
        self.assertIsNotNone(item)
        self.assertEqual(item.content_type, "bundle")
        self.assertEqual(item.image_count, 2)
        self.assertIsNotNone(item.thumb_blob)

        loaded = repo.get_bundle_item(item.id)
        self.assertIsNotNone(loaded)
        loaded_item, loaded_images = loaded
        self.assertEqual(loaded_item.text, "bundle-text")
        self.assertEqual(len(loaded_images), 2)
        self.assertEqual(loaded_images[0].image_blob, b"img-a")
        self.assertEqual(loaded_images[1].image_blob, b"img-b")

    def test_bundle_dedupe_same_content(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        images = [{"image_blob": b"same", "mime_type": "image/png", "width": 1, "height": 1}]
        first = repo.create_bundle_item(tab_id, "same-text", images)
        second = repo.create_bundle_item(tab_id, "same-text", images)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)

    def test_update_bundle_item(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.create_bundle_item(
            tab_id,
            "old",
            [{"image_blob": b"old-img", "mime_type": "image/png", "width": 10, "height": 10}],
        )
        self.assertIsNotNone(item)
        updated = repo.update_bundle_item(
            item.id,
            "new-text",
            [{"image_blob": b"new-img", "mime_type": "image/png", "width": 20, "height": 30}],
        )
        self.assertEqual(updated.content_type, "bundle")
        self.assertEqual(updated.image_count, 1)
        self.assertIsNotNone(updated.thumb_blob)
        loaded = repo.get_bundle_item(item.id)
        self.assertIsNotNone(loaded)
        loaded_item, loaded_images = loaded
        self.assertEqual(loaded_item.text, "new-text")
        self.assertEqual(loaded_images[0].image_blob, b"new-img")

    def test_create_mixed_item_preserves_segment_order(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.create_mixed_item(
            tab_id,
            [
                {"type": "image", "image_blob": b"img-first", "mime_type": "image/png", "width": 8, "height": 8},
                {"type": "text", "content": "text-after"},
            ],
        )

        self.assertEqual(item.content_type, "rich")
        segments = repo.get_item_rich_segments(item.id)
        self.assertEqual([seg["type"] for seg in segments], ["image", "text"])
        self.assertEqual(segments[0]["image_blob"], b"img-first")
        self.assertEqual(segments[1]["content"], "text-after")

    def test_batch_settings_round_trip(self) -> None:
        # 设置页「应用」要把十几个键一起读回来确认，逐条开连接太贵，
        # 批量读写必须和单条读写语义一致（包括缺失键返回 None）。
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        repo.set_settings({"batch_a": "1", "batch_b": "hello", "batch_c": "0"})
        self.assertEqual(repo.get_setting("batch_a"), "1")
        self.assertEqual(repo.get_setting("batch_b"), "hello")
        repo.set_settings({"batch_b": "updated"})
        values = repo.get_settings(("batch_a", "batch_b", "batch_missing", "batch_a"))
        self.assertEqual(
            values,
            {"batch_a": "1", "batch_b": "updated", "batch_missing": None},
        )
        self.assertEqual(repo.get_settings(()), {})

    def test_capture_tab_setting_initialized(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        first_tab_id = _tab_ids(repo)[0]
        capture_tab_id = repo.get_setting("capture_tab_id")
        self.assertEqual(capture_tab_id, str(first_tab_id))

    def test_note_is_persisted_and_editable(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        text_item = repo.upsert_text_item(tab_id, "hello")
        self.assertIsNotNone(text_item)

        edited = repo.update_item_text(text_item.id, "hello edited", note="我的备注")
        self.assertEqual(edited.note, "我的备注")

        bundle_item = repo.create_bundle_item(
            tab_id,
            "bundle",
            [{"image_blob": b"img", "mime_type": "image/png", "width": 1, "height": 1}],
            note="图文备注",
        )
        self.assertIsNotNone(bundle_item)
        self.assertEqual(bundle_item.note, "图文备注")

        loaded = repo.get_bundle_item(bundle_item.id)
        self.assertIsNotNone(loaded)
        loaded_item, _ = loaded
        self.assertEqual(loaded_item.note, "图文备注")

    def test_bundle_dedupe_ignores_note(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        images = [{"image_blob": b"same", "mime_type": "image/png", "width": 1, "height": 1}]
        first = repo.create_bundle_item(tab_id, "same-text", images, note="备注A")
        second = repo.create_bundle_item(tab_id, "same-text", images, note="备注B")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(second.note, "备注A")

    def test_delete_snapshot_restores_text_item(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.upsert_text_item(tab_id, "undo me")
        self.assertIsNotNone(item)
        snapshot = repo.delete_item_with_snapshot(item.id)
        self.assertIsNotNone(snapshot)
        self.assertEqual(repo.list_items(tab_id), [])
        restored = repo.restore_deleted_item(snapshot)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.id, item.id)
        self.assertEqual(restored.text, "undo me")
        self.assertEqual([row.id for row in repo.list_items(tab_id)], [item.id])

    def test_delete_snapshot_restores_bundle_images(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.create_bundle_item(
            tab_id,
            "bundle",
            [{"image_blob": b"image-data", "mime_type": "image/png", "width": 1, "height": 1}],
        )
        self.assertIsNotNone(item)
        snapshot = repo.delete_item_with_snapshot(item.id)
        self.assertIsNotNone(snapshot)
        restored = repo.restore_deleted_item(snapshot)
        self.assertIsNotNone(restored)
        bundle = repo.get_bundle_item(restored.id)
        self.assertIsNotNone(bundle)
        _, images = bundle
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].image_blob, b"image-data")

    def test_raw_snapshot_upsert_and_parts(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parts = [
            {"mime_type": "text/plain", "payload_blob": b"hello"},
            {"mime_type": "text/html", "payload_blob": b"<b>hello</b>"},
        ]
        item = repo.upsert_raw_snapshot_item(tab_id, parts, "hello")
        self.assertIsNotNone(item)
        self.assertEqual(item.content_type, "raw_snapshot")
        loaded_parts = repo.get_raw_snapshot_parts(item.id)
        self.assertEqual(len(loaded_parts), 2)
        self.assertEqual(loaded_parts[0].mime_type, "text/plain")
        self.assertEqual(loaded_parts[1].mime_type, "text/html")

    def test_raw_snapshot_dedupe_same_payload(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parts_a = [
            {"mime_type": "text/plain", "payload_blob": b"abc"},
            {"mime_type": "text/html", "payload_blob": b"<p>abc</p>"},
        ]
        parts_b = [
            {"mime_type": "text/html", "payload_blob": b"<p>abc</p>"},
            {"mime_type": "text/plain", "payload_blob": b"abc"},
        ]
        first = repo.upsert_raw_snapshot_item(tab_id, parts_a, "abc", captured_at_ms=1000)
        second = repo.upsert_raw_snapshot_item(tab_id, parts_b, "abc", captured_at_ms=1500)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)

    def test_raw_snapshot_within_one_second_dedupes_repeated_captures(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parts = [{"mime_type": "text/plain", "payload_blob": b"same"}]

        first = repo.upsert_raw_snapshot_item(tab_id, parts, "same", captured_at_ms=1000)
        second = repo.upsert_raw_snapshot_item(tab_id, parts, "same", captured_at_ms=1800)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(repo.list_items(tab_id)), 1)

    def test_raw_snapshot_after_one_second_creates_new_item(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parts = [{"mime_type": "text/plain", "payload_blob": b"same"}]

        first = repo.upsert_raw_snapshot_item(tab_id, parts, "same", captured_at_ms=1000)
        second = repo.upsert_raw_snapshot_item(tab_id, parts, "same", captured_at_ms=2201)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(len(repo.list_items(tab_id)), 2)

    def test_insert_parsed_item_files(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parsed = ParsedClipboardItem(
            item_type="files",
            display_text="a.txt 等 2 个文件",
            plain_text=r"C:\tmp\a.txt\nC:\tmp\b.txt",
            html_text="",
            image_blob=None,
            thumb_blob=None,
            width=None,
            height=None,
            file_paths=[r"C:\tmp\a.txt", r"C:\tmp\b.txt"],
            mime_formats=["text/uri-list"],
            raw_parts=[{"mime_type": "text/uri-list", "payload_blob": b"file:///C:/tmp/a.txt"}],
        )
        item = repo.insert_parsed_item(tab_id, parsed, captured_at_ms=1000)
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item.content_type, "files")
        self.assertEqual(item.file_paths, [r"C:\tmp\a.txt", r"C:\tmp\b.txt"])
        typed_payload = repo.get_item_payload_typed(item.id)
        self.assertIsNotNone(typed_payload)
        assert typed_payload is not None
        self.assertEqual(typed_payload["content_type"], "files")
        self.assertEqual(len(typed_payload["file_paths"]), 2)

    def test_insert_parsed_item_special_window_dedupe(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        parsed = ParsedClipboardItem(
            item_type="special",
            display_text="[特殊内容]",
            plain_text="",
            html_text="",
            image_blob=None,
            thumb_blob=None,
            width=None,
            height=None,
            file_paths=[],
            mime_formats=["application/x-qt-windows-mime;value=\"PixPinData\""],
            raw_parts=[{"mime_type": "application/x-qt-windows-mime;value=\"PixPinData\"", "payload_blob": b"\x01\x02"}],
        )
        first = repo.insert_parsed_item(tab_id, parsed, captured_at_ms=1000)
        second = repo.insert_parsed_item(tab_id, parsed, captured_at_ms=1800)
        third = repo.insert_parsed_item(tab_id, parsed, captured_at_ms=2201)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        assert first is not None and second is not None and third is not None
        self.assertEqual(first.id, second.id)
        self.assertNotEqual(second.id, third.id)

    @staticmethod
    def _special_parsed(payload: bytes) -> ParsedClipboardItem:
        return ParsedClipboardItem(
            item_type="special",
            display_text="[特殊内容]",
            plain_text="",
            html_text="",
            image_blob=None,
            thumb_blob=None,
            width=None,
            height=None,
            file_paths=[],
            mime_formats=["application/x-qt-windows-mime;value=\"PixPinData\""],
            raw_parts=[
                {
                    "mime_type": "application/x-qt-windows-mime;value=\"PixPinData\"",
                    "payload_blob": payload,
                }
            ],
        )

    def test_insert_parsed_item_ex_flags_duplicate_and_eviction(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=1)
        tab_id = _tab_ids(repo)[0]

        first, created_first, evicted_first = repo.insert_parsed_item_ex(
            tab_id, self._special_parsed(b"\x01"), captured_at_ms=1000
        )
        dup, created_dup, evicted_dup = repo.insert_parsed_item_ex(
            tab_id, self._special_parsed(b"\x01"), captured_at_ms=1500
        )
        other, created_other, evicted_other = repo.insert_parsed_item_ex(
            tab_id, self._special_parsed(b"\x02"), captured_at_ms=4000
        )
        assert first is not None and dup is not None and other is not None

        # 窗口内重复抓取复用旧行，调用方据此跳过整表刷新
        self.assertTrue(created_first)
        self.assertFalse(created_dup)
        self.assertTrue(created_other)
        self.assertEqual(first.id, dup.id)
        self.assertNotEqual(dup.id, other.id)

        # 超出容量时要回报被裁掉的 id，列表才能只删一行而不是整表重建
        self.assertEqual(evicted_first, [])
        self.assertEqual(evicted_dup, [])
        self.assertEqual(evicted_other, [first.id])

    def test_insert_parsed_item_image_skips_duplicate_mime_parts(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        png = b"\x89PNG\r\n\x1a\n" + b"payload-bytes"
        parsed = ParsedClipboardItem(
            item_type="image",
            display_text="[图片] 1x1",
            plain_text="",
            html_text="",
            image_blob=png,
            thumb_blob=None,
            width=1,
            height=1,
            file_paths=[],
            mime_formats=["image/png", "image/bmp"],
            raw_parts=[
                {"mime_type": "image/png", "payload_blob": png},
                {"mime_type": "image/bmp", "payload_blob": b"dib-bytes"},
            ],
        )
        item, created, evicted = repo.insert_parsed_item_ex(
            tab_id, parsed, captured_at_ms=1000
        )
        assert item is not None
        self.assertTrue(created)
        self.assertEqual(evicted, [])
        # 图片的粘贴/导出都读 items.image_blob，原格式副本不该再落库
        payload = repo.get_item_payload_typed(item.id)
        assert payload is not None
        self.assertEqual(payload["raw_parts"], [])
        self.assertEqual(payload["image_blob"], png)
        self.assertEqual(repo.get_item_payload(item.id), png)

    def test_search_items_all_tabs_can_run_off_main_thread(self) -> None:
        """搜索用独立连接，后台线程并发查询时不会和主线程抢同一个连接。"""
        import threading

        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "后台搜索关键词-alpha")
        repo.upsert_text_item(tab_id, "无关内容-beta")

        results: list[tuple] = []
        errors: list[Exception] = []
        barrier = threading.Barrier(3)

        def search() -> None:
            try:
                barrier.wait(timeout=10)
                rows = repo.search_items_all_tabs("alpha")
                results.append((threading.get_ident(), [r.text for r in rows]))
            except Exception as exc:  # noqa: BLE001 - 测试要的就是把异常带回来
                errors.append(exc)

        def read_tab() -> None:
            try:
                barrier.wait(timeout=10)
                repo.list_items(tab_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [
            threading.Thread(target=search),
            threading.Thread(target=search),
            threading.Thread(target=read_tab),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            self.assertFalse(thread.is_alive(), "数据库查询线程卡死")

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        for _ident, texts in results:
            self.assertEqual(texts, ["后台搜索关键词-alpha"])

    def test_vacuum_database_shrinks_file(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=1200)
        tab_id = _tab_ids(repo)[0]
        filler = "x" * 4096
        for i in range(1200):
            repo.upsert_text_item(tab_id, f"{filler}-{i}")
        self.assertGreater(repo.database_size_bytes(), 1024 * 1024)

        repo.set_tab_capacity(tab_id, 100)
        deleted = repo.enforce_tab_capacity_now(tab_id)
        self.assertEqual(deleted, 1100)
        self.assertEqual(len(repo.list_items(tab_id)), 100)

        before = repo.database_size_bytes()
        reported_before, reported_after = repo.vacuum_database()

        self.assertEqual(reported_before, before)
        self.assertEqual(reported_after, repo.database_size_bytes())
        # 删掉的 1100 条大文本必须真的把空间还回来，而不只是标记删除
        self.assertLess(reported_after, before - 1024 * 1024)
        self.assertEqual(repo.stats()["items"], 100)

    def test_search_items_all_tabs_hits_multiple_tabs(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_ids = _tab_ids(repo)
        repo.upsert_text_item(tab_ids[0], "alpha-全局检索")
        repo.upsert_text_item(tab_ids[1], "beta-全局检索")

        rows = repo.search_items_all_tabs("全局检索")
        hit_tabs = {item.tab_id for item in rows}
        self.assertIn(tab_ids[0], hit_tabs)
        self.assertIn(tab_ids[1], hit_tabs)

    def test_search_items_all_tabs_hits_note_and_body(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        item = repo.upsert_text_item(tab_id, "正文关键字")
        self.assertIsNotNone(item)
        assert item is not None
        repo.update_item_note(item.id, "备注关键字")

        body_hits = repo.search_items_all_tabs("正文关键字")
        note_hits = repo.search_items_all_tabs("备注关键字")
        self.assertTrue(any(row.id == item.id for row in body_hits))
        self.assertTrue(any(row.id == item.id for row in note_hits))

    def test_search_items_all_tabs_empty_query_returns_empty(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        repo.upsert_text_item(tab_id, "anything")

        self.assertEqual(repo.search_items_all_tabs(""), [])
        self.assertEqual(repo.search_items_all_tabs("   "), [])

    def test_search_items_all_tabs_escapes_like_wildcards(self) -> None:
        repo = self._make_repo(self.db_path, max_items_per_tab=500)
        tab_id = _tab_ids(repo)[0]
        exact = repo.upsert_text_item(tab_id, "100%_done")
        fuzzy = repo.upsert_text_item(tab_id, "100XXdone")
        self.assertIsNotNone(exact)
        self.assertIsNotNone(fuzzy)

        rows = repo.search_items_all_tabs("100%_done")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].text, "100%_done")
