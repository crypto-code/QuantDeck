"""Single entry point for packaged/desktop builds.

    python -m app.cli api           # FastAPI app on QUANTDECK_API_PORT (default 8011)
    python -m app.cli worker        # ML worker on QUANTDECK_WORKER_PORT (default 8010)
    python -m app.cli scheduler     # Standalone scheduler process (production deployments)

Paths and ports come from the environment (see app.config), so a launcher such as the
Electron shell only needs to set QUANTDECK_DATA_DIR / *_PORT before spawning.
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
        os.environ["QUANTDECK_WORKER_PORT"] = str(port)
    from app.ml.worker import main

    main()


def _run_scheduler() -> None:
    import asyncio
    import signal

    from app.jobs.scheduler import run_scheduler

    asyncio.run(run_scheduler())


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quantdeck")
    sub = parser.add_subparsers(dest="cmd", required=True)
    api = sub.add_parser("api", help="run the API server")
    api.add_argument("--host")
    api.add_argument("--port", type=int)
    worker = sub.add_parser("worker", help="run the ML worker")
    worker.add_argument("--port", type=int)
    sub.add_parser("scheduler", help="run the background scheduler as a standalone process")
    return parser


def main(argv: list[str] | None = None) -> int:
    import multiprocessing

    multiprocessing.freeze_support()  # PyInstaller builds re-enter here for spawned children

    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

    args = _build_parser().parse_args(argv)

    if args.cmd == "api":
        _run_api(args.host, args.port)
    elif args.cmd == "worker":
        _run_worker(args.port)
    elif args.cmd == "scheduler":
        _run_scheduler()
    return 0


if __name__ == "__main__":
    sys.exit(main())
