# PyInstaller spec: two executables sharing one folder.
#   CADAIPreprocessor.exe  - windowed GUI
#   cadai-cli.exe          - console (run / selftest)
# Build:  python -m PyInstaller packaging/cad_ai_preprocessor.spec --noconfirm
from pathlib import Path

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "cad_ai" / "lisp" / "probe.lsp"), "cad_ai/lisp")]
hidden = ["rtree", "shapely", "networkx", "pymupdf", "ezdxf", "pydantic"]
excludes = ["tkinter", "matplotlib", "IPython", "pytest"]

gui_a = Analysis([str(ROOT / "gui_main.py")], pathex=[str(ROOT)], datas=datas, hiddenimports=hidden,
                 excludes=excludes)
cli_a = Analysis([str(ROOT / "cli.py")], pathex=[str(ROOT)], datas=datas, hiddenimports=hidden,
                 excludes=excludes)

gui_pyz = PYZ(gui_a.pure)
cli_pyz = PYZ(cli_a.pure)

gui_exe = EXE(gui_pyz, gui_a.scripts, [], exclude_binaries=True, name="CADAIPreprocessor",
              console=False, upx=False)
cli_exe = EXE(cli_pyz, cli_a.scripts, [], exclude_binaries=True, name="cadai-cli",
              console=True, upx=False)

coll = COLLECT(gui_exe, gui_a.binaries, gui_a.datas, cli_exe, cli_a.binaries, cli_a.datas,
               upx=False, name="CADAIPreprocessor")
