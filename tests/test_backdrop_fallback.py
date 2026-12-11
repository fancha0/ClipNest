from __future__ import annotations

import dataclasses
import unittest
from unittest import mock

from clipboard_manager.ui import main_window
from clipboard_manager.ui.theme import (
    build_app_stylesheet,
    build_theme_tokens_from_appearance,
    default_appearance_settings,
    window_backdrop_alpha,
)

# 用户机器上 acrylic 可能静默失效（远程桌面 / 关闭「透明效果」/ 精简系统）。
# 那时「通透」档的 window_alpha=26 会把文字直接糊在桌面上，所以要降级成
# 「磨砂」档；这里锁住降级规则，免得以后被改回去。


def render(appearance):
    """_render_appearance 只用到参数，不需要真的建窗口。"""
    return main_window.MainWindow._render_appearance(None, appearance)


class BackdropFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.appearance = dataclasses.replace(
            default_appearance_settings(), glass_strength="transparent"
        )

    def test_downgrades_to_glass_when_system_backdrop_unsupported(self) -> None:
        with mock.patch.object(main_window, "backdrop_supported", return_value=False):
            rendered = render(self.appearance)
        self.assertEqual(rendered.glass_strength, "glass")
        # 用户的选择本身不能被改写，否则关掉透明效果再打开就回不去了。
        self.assertEqual(self.appearance.glass_strength, "transparent")

    def test_keeps_transparent_when_system_backdrop_supported(self) -> None:
        with mock.patch.object(main_window, "backdrop_supported", return_value=True):
            rendered = render(self.appearance)
        self.assertIs(rendered, self.appearance)

    def test_user_disabled_blur_is_not_touched(self) -> None:
        appearance = dataclasses.replace(self.appearance, backdrop_blur=False)
        with mock.patch.object(main_window, "backdrop_supported", return_value=False):
            rendered = render(appearance)
        # 关掉背景模糊时窗口本来就不透明（window_alpha 168），不需要再降级。
        self.assertIs(rendered, appearance)

    def test_downgraded_tokens_stop_being_see_through(self) -> None:
        with mock.patch.object(main_window, "backdrop_supported", return_value=False):
            rendered = render(self.appearance)
        tokens = build_theme_tokens_from_appearance(rendered)
        # 降级后不能再是「几乎全透」的 26，否则文字会糊在桌面上。
        self.assertGreaterEqual(window_backdrop_alpha(tokens), 150)

    def test_blur_toggle_does_not_change_the_stylesheet(self) -> None:
        # 背景模糊以前会改 stylesheet，应用一次要重新 polish 整个应用
        # （设置窗口开着约 0.6~0.8 秒）。现在透明度由 GlassBackdrop 绘制，
        # 开关模糊必须保持 stylesheet 不变，否则又会退化成卡顿。
        base = build_theme_tokens_from_appearance(
            dataclasses.replace(self.appearance, backdrop_blur=True)
        )
        no_blur = build_theme_tokens_from_appearance(
            dataclasses.replace(self.appearance, backdrop_blur=False)
        )
        self.assertEqual(
            build_app_stylesheet(base), build_app_stylesheet(no_blur)
        )
        self.assertEqual(window_backdrop_alpha(base), 26)
        self.assertEqual(window_backdrop_alpha(no_blur), 168)

    def test_fallback_still_uses_the_user_palette(self) -> None:
        custom = dataclasses.replace(self.appearance, window_bg="#123456")
        with mock.patch.object(main_window, "backdrop_supported", return_value=False):
            rendered = render(custom)
        self.assertEqual(rendered.window_bg, "#123456")


if __name__ == "__main__":
    unittest.main()
