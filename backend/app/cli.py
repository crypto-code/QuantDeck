"""Single entry point for packaged/desktop builds.

    python -m app.cli api       # FastAPI app on ALPHASCOPE_API_PORT (default 8011)
    python -m app.cli worker    # ML worker on ALPHASCOPE_WORKER_PORT (default 8010)

Paths and ports come from the environment (see app.config), so a launcher such as the
Electron shell only needs to set ALPHASCOPE_DATA_DIR / *_PORT before spawning.
"""
from __future__ import annotations

import argparse
import os
import sys


def _run_api(host: str | None, port: int | None) -> None:
    import uvicorn

    from app.config import settings

    uvicorn.run(
        "app.main:app",
        host=host or settings.api_host,
        port=port or settings.api_port,
        log_level=settings.log_level.lower(),
    )


def _run_worker(port: int | None) -> None:
    if port:
        os.environ["ALPHASCOPE_WORKER_PORT"] = str(port)
    from app.ml.worker import main

    main()


def main(argv: list[str] | None = None) -> int:
    import multiprocessing

    multiprocessing.freeze_support()  # PyInstaller builds re-enter here for spawned children
    parser = argparse.ArgumentParser(prog="alphascope")
    sub = parser.add_subparsers(dest="cmd", required=True)
    api = sub.add_parser("api", help="run the API server")
    api.add_argument("--host")
    api.add_argument("--port", type=int)
    worker = sub.add_parser("worker", help="run the ML worker")
    worker.add_argument("--port", type=int)
    args = parser.parse_args(argv)

    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

    if args.cmd == "api":
        _run_api(args.host, args.port)
    else:
        _run_worker(args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
