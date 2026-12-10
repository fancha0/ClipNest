from __future__ import annotations

import ctypes
import logging
import sys

logger = logging.getLogger(__name__)

_ACCENT_DISABLED = 0
_ACCENT_ENABLE_BLURBEHIND = 3
_ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
_WCA_ACCENT_POLICY = 19
# Flags that make the acrylic fill the whole client area including rounded corners.
_ACCENT_FLAGS = 0x20 | 0x40 | 0x80 | 0x100


class _AccentPolicy(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint),
        ("AnimationId", ctypes.c_int),
    ]


class _WinCompAttrData(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.POINTER(_AccentPolicy)),
        ("SizeOfData", ctypes.c_size_t),
    ]


def _available() -> bool:
    return sys.platform == "win32"


_BACKDROP_SUPPORTED: bool | None = None


def backdrop_supported() -> bool:
    """系统这边到底允不允许窗口透明/模糊。

    acrylic 会在这几种情况静默失效，失败时不会有任何报错：
      * 远程桌面（RDP）会话：Windows 直接关掉透明效果；
      * 设置里关掉「透明效果」（EnableTransparency = 0）；
      * 精简系统 / 驱动异常 / 省电模式。

    失效时装了 acrylic 的窗口只剩我们自己画的底色；「通透」档的
    window_alpha 只有 26，等于把文字直接糊在桌面上。所以这里给一个
    保守探测：只有明确知道不支持时才返回 False。
    """
    global _BACKDROP_SUPPORTED
    if _BACKDROP_SUPPORTED is not None:
        return _BACKDROP_SUPPORTED
    supported = True
    if not _available():
        supported = False
    else:
        try:
            # SM_REMOTESESSION
            if ctypes.windll.user32.GetSystemMetrics(0x1000):
                supported = False
        except Exception:
            logger.debug("remote session probe failed", exc_info=True)
        if supported:
            try:
                import winreg

                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                ) as key:
                    value = winreg.QueryValueEx(key, "EnableTransparency")[0]
                if not int(value):
                    supported = False
            except OSError:
                # 键不存在（未登录桌面 / 精简系统）时不要误判，维持开启。
                pass
            except Exception:
                logger.debug("transparency probe failed", exc_info=True)
    _BACKDROP_SUPPORTED = supported
    if not supported:
        logger.info("[UI] system backdrop unsupported; falling back to opaque glass")
    return supported


def _apply(hwnd: int, accent_state: int, gradient_color: int) -> bool:
    if not _available() or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        set_attr = user32.SetWindowCompositionAttribute
        set_attr.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WinCompAttrData)]
        set_attr.restype = ctypes.c_int
        accent = _AccentPolicy(accent_state, _ACCENT_FLAGS, gradient_color, 0)
        data = _WinCompAttrData(
            _WCA_ACCENT_POLICY,
            ctypes.pointer(accent),
            ctypes.sizeof(accent),
        )
        return bool(set_attr(ctypes.c_void_p(int(hwnd)), ctypes.byref(data)))
    except Exception:
        logger.debug("SetWindowCompositionAttribute failed", exc_info=True)
        return False


def argb_tint(color_hex: str, alpha: int) -> int:
    """Pack #rrggbb + alpha into the 0xAABBGGRR value the accent policy expects."""
    text = (color_hex or "").strip().lstrip("#")
    if len(text) != 6:
        text = "f6fafe"
    try:
        r = int(text[0:2], 16)
        g = int(text[2:4], 16)
        b = int(text[4:6], 16)
    except ValueError:
        r, g, b = 0xF6, 0xFA, 0xFE
    a = max(0, min(255, int(alpha)))
    return (a << 24) | (b << 16) | (g << 8) | r


def apply_acrylic(hwnd: int, tint_argb: int) -> bool:
    return _apply(hwnd, _ACCENT_ENABLE_ACRYLICBLURBEHIND, tint_argb)


def apply_blur(hwnd: int, tint_argb: int) -> bool:
    return _apply(hwnd, _ACCENT_ENABLE_BLURBEHIND, tint_argb)


def disable_backdrop(hwnd: int) -> bool:
    return _apply(hwnd, _ACCENT_DISABLED, 0)
