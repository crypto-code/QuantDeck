# PyInstaller spec — one-folder build of the QuantDeck backend (API + ML worker).
# Build from the repo root:  backend/.venv/bin/pyinstaller desktop/pyinstaller/quantdeck.spec \
#     --distpath build/pyinstaller --workpath build/pyinstaller-work --noconfirm
# Entry point is app.cli (`quantdeck api` / `quantdeck worker`).
# Note: torch makes the bundle large (>1.5 GB). Trained models are NOT bundled; they are
# downloaded/trained on first run into the user data dir.
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
BACKEND = os.path.join(ROOT, "backend")

hiddenimports = collect_submodules("app") + [
    "aiosqlite", "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on", "sklearn.utils._typedefs",
]
datas, binaries = [], []
for pkg in (
    "torch", "torchvision", "transformers", "safetensors",
    "apscheduler", "sqlalchemy", "sqlmodel",
    "fastapi", "starlette", "httpx",
    "pydantic", "pydantic_settings",
    "aiosqlite", "websockets",
    "yfinance", "lightgbm", "sklearn", "scipy",
    "pandas_market_calendars", "lxml",
    "optuna", "shap",
    "sentence_transformers",
):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    [os.path.join(BACKEND, "app", "cli.py")],
    pathex=[BACKEND],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "IPython", "jupyter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="quantdeck", console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="quantdeck")
