# -*- mode: python ; coding: utf-8 -*-


from pathlib import Path

_pyside6_dir = Path(r"C:\Users\lll\Desktop\jianqieban\.venv\Lib\site-packages\PySide6")
# 仅补充 Qt 运行时真正需要的 VC 运行库。
# vccorlib140/vcamp140/vcomp140/concrt140/msvcp140_codecvt_ids 为
# C++/CX、OpenMP 等组件，Qt 用不到；新版会引入旧系统缺失的依赖，
# 曾在部分电脑上导致 “找不到指定的程序”，故不打包。
_pyside6_runtime_dlls = [
    (str(_pyside6_dir / name), "PySide6")
    for name in (
        "MSVCP140.dll",
        "MSVCP140_1.dll",
        "MSVCP140_2.dll",
        "VCRUNTIME140.dll",
        "VCRUNTIME140_1.dll",
    )
    if (_pyside6_dir / name).exists()
]
a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=_pyside6_runtime_dlls,
    datas=[('C:\\Users\\lll\\Desktop\\jianqieban\\assets\\\\clipnest.ico', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=["pyi_rth_clipnest_dlls.py"],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# 排除 Windows 系统 UCRT / api-set 组件：目标系统自带，
# 随构建机打包新版反而会遮蔽系统版本，导致旧系统加载失败。
_excluded_system_dlls = ("api-ms-win-", "ucrtbase", "ucrtbased")
a.binaries = [
    entry for entry in a.binaries
    if not entry[0].lower().startswith(_excluded_system_dlls)
]
pyz = PYZ(a.pure)

# 从 clipboard_manager/version.py 生成 exe 的版本资源，保证右键属性里的版本
# 与安装包、自动更新清单始终一致（单一版本来源）。
import re as _re

_root = Path(SPECPATH)
_version_source = (_root / "clipboard_manager" / "version.py").read_text(encoding="utf-8")
_match = _re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', _version_source)
APP_VERSION = _match.group(1) if _match else "0.0.0"
_numbers = [int(part) for part in _re.findall(r"\d+", APP_VERSION)][:4]
_numbers += [0] * (4 - len(_numbers))
_filevers = tuple(_numbers)
_version_info_path = _root / "build" / "clipnest_version_info.txt"
_version_info_path.parent.mkdir(parents=True, exist_ok=True)
_version_info_path.write_text(
    f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_filevers!r},
    prodvers={_filevers!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
    ),
  kids=[
    StringFileInfo(
      [
      StringTable(
        u'080404B0',
        [StringStruct(u'CompanyName', u'fancha0'),
        StringStruct(u'FileDescription', u'ClipNest'),
        StringStruct(u'FileVersion', u'{APP_VERSION}'),
        StringStruct(u'InternalName', u'ClipNest'),
        StringStruct(u'LegalCopyright', u'Copyright (C) 2026 fancha0'),
        StringStruct(u'OriginalFilename', u'ClipNest.exe'),
        StringStruct(u'ProductName', u'ClipNest'),
        StringStruct(u'ProductVersion', u'{APP_VERSION}')])
      ]),
    VarFileInfo([VarStruct(u'Translation', [2052, 1200])])
  ]
)
""",
    encoding="utf-8",
)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ClipNest',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:\\Users\\lll\\Desktop\\jianqieban\\assets\\clipnest.ico'],
    version=str(_version_info_path),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ClipNest',
)
