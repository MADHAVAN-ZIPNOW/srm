# pyinstaller build.spec   ->   dist\RemoteDesktopClient.exe
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas, binaries, hiddenimports = [], [], []
# Native libraries PyInstaller cannot discover by reading the imports.
for package in ("aiortc", "av", "windows_capture", "cv2"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += collect_submodules("keyring.backends") + ["pystray._win32"]

analysis = Analysis(
    ["launcher.py"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["pytest", "playwright"],
)
pyz = PYZ(analysis.pure)
# Deliberately a normal, visible program: named, with a window and a tray icon.
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="RemoteDesktopClient",
    console=False,
    upx=False,
)
