# Bauplan für PyInstaller:  pyinstaller pseudonymisierer.spec
a = Analysis(["pseudo_app/__main__.py"], pathex=["."],
             excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "pytest", "xlwt"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Pseudonymisierer", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Pseudonymisierer", upx=False)
