from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from clipboard_manager.controller import AppController
from clipboard_manager.repository import ClipRepository


class TitlebarPinPersistenceTests(unittest.TestCase):
    def test_pin_toggle_is_persisted(self) -> None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="clipnest-pintest-"))
        repository = ClipRepository(tmp_dir / "test.db")
        try:
            controller = AppController(
                repository=repository,
                window=mock.MagicMock(),
                clipboard_service=mock.MagicMock(),
                focus_service=mock.MagicMock(),
                hotkey_service=mock.MagicMock(),
                paste_service=mock.MagicMock(),
            )
            controller._on_always_on_top_changed(True)
            self.assertTrue(controller._always_on_top)
            self.assertEqual(repository.get_setting("always_on_top"), "1")

            controller._on_always_on_top_changed(False)
            self.assertFalse(controller._always_on_top)
            self.assertEqual(repository.get_setting("always_on_top"), "0")
        finally:
            repository.close()


if __name__ == "__main__":
    unittest.main()
