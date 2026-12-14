"""Versioned model artifacts: manifests, checksums, promotion and rollback.

Layout under ``settings.model_dir``::

    versions/<ts>-<hash>/<arch>/h<N>/...      one directory per training run
    versions/<ts>-<hash>/ensemble_h<N>.json
    versions/<ts>-<hash>/manifest.json        checksums, metrics, feature quantiles
    current.json                               {version, promoted_at, previous}
    <arch>/h<N>/..., ensemble_h<N>.json        legacy flat layout (version "legacy")

Everything here is plain filesystem work so both the API process and the ML worker can use it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

LEGACY = "legacy"
MANIFEST = "manifest.json"
CURRENT = "current.json"
KEEP_VERSIONS = 5
IC_TOLERANCE = 0.005
QUANTILES = tuple(round(q / 10, 1) for q in range(1, 10))  # deciles


# -- paths --------------------------------------------------------------------

def versions_dir() -> Path:
    return settings.model_dir / "versions"


def current_path() -> Path:
    return settings.model_dir / CURRENT


def version_root(version: str) -> Path:
    if version == LEGACY:
        return settings.model_dir
    return versions_dir() / version


def legacy_available() -> bool:
    return any(settings.model_dir.glob("ensemble_h*.json"))


def new_version_id(config: dict[str, Any] | None = None) -> str:
    stamp = utcnow().strftime("%Y%m%d%H%M%S")
    payload = json.dumps(config or {}, sort_keys=True, default=str) + stamp + os.urandom(4).hex()
    return f"{stamp}-{hashlib.sha1(payload.encode()).hexdigest()[:7]}"


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=3,
        )
        return out.stdout.strip() or None if out.returncode == 0 else None
    except Exception:
        return None


# -- checksums / manifest -----------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_checksums(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != MANIFEST and not path.name.startswith(".")
    }


def write_manifest(root: Path, **fields: Any) -> dict[str, Any]:
    manifest = {
        "version": root.name,
        "created_at": iso(utcnow()),
        "git_sha": git_sha(),
        **fields,
        "files": file_checksums(root),
    }
    _atomic_write(root / MANIFEST, manifest)
    return manifest


def read_manifest(version_or_root: str | Path) -> dict[str, Any] | None:
    root = version_root(version_or_root) if isinstance(version_or_root, str) else version_or_root
    path = root / MANIFEST
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def verify(version: str) -> tuple[bool, list[str]]:
    """Check every file listed in the manifest against its sha256."""
    if version == LEGACY:
        return (legacy_available(), [] if legacy_available() else ["no legacy artifacts"])
    root = version_root(version)
    if not root.is_dir():
        return False, ["missing directory"]
    manifest = read_manifest(root)
    if not manifest:
        return False, ["missing manifest"]
    problems = []
    for rel, expected in (manifest.get("files") or {}).items():
        path = root / rel
        if not path.is_file():
            problems.append(f"missing {rel}")
        elif sha256_file(path) != expected:
            problems.append(f"checksum mismatch {rel}")
    return not problems, problems


# -- current pointer ----------------------------------------------------------

def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_current() -> dict[str, Any] | None:
    path = current_path()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text())
        return payload if isinstance(payload, dict) and payload.get("version") else None
    except Exception:
        return None


def current_stamp() -> tuple[int, int] | None:
    """Cheap change detector for current.json (mtime_ns, size)."""
    try:
        stat = current_path().stat()
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def incumbent_version() -> str | None:
    current = read_current()
    if current:
        return str(current["version"])
    return LEGACY if legacy_available() else None


def promote(version: str, *, reason: str = "promoted") -> dict[str, Any]:
    previous = incumbent_version()
    payload = {
        "version": version,
        "promoted_at": iso(utcnow()),
        "previous": previous if previous != version else (read_current() or {}).get("previous"),
        "reason": reason,
    }
    _atomic_write(current_path(), payload)
    return payload


def rollback(version: str | None = None) -> dict[str, Any]:
    current = read_current()
    target = version or (current or {}).get("previous")
    if not target:
        raise ValueError("No previous version to roll back to")
    if target != LEGACY and not version_root(target).is_dir():
        raise ValueError(f"Unknown version {target}")
    ok, problems = verify(target)
    if not ok:
        raise ValueError(f"Version {target} failed verification: {'; '.join(problems[:3])}")
    return promote(target, reason="rollback")


def resolve() -> tuple[Path, str, list[str]]:
    """Pick the artifact root: current -> previous -> legacy flat layout.

    Returns (root, version, problems) where problems explains any fallback.
    """
    problems: list[str] = []
    current = read_current()
    candidates: list[str] = []
    if current:
        candidates.append(str(current["version"]))
        if current.get("previous"):
            candidates.append(str(current["previous"]))
    for version in candidates:
        ok, issues = verify(version)
        if ok:
            return version_root(version), version, problems
        problems.append(f"{version}: {'; '.join(issues[:3])}")
        log.error("Model version %s failed verification: %s", version, issues[:5])
    return settings.model_dir, LEGACY, problems


# -- listing / pruning --------------------------------------------------------

def _version_dirs() -> list[Path]:
    base = versions_dir()
    if not base.is_dir():
        return []
    return sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)


def list_versions() -> dict[str, Any]:
    current = read_current() or {}
    items = []
    for path in _version_dirs():
        manifest = read_manifest(path) or {}
        items.append(
            {
                "version": path.name,
                "created_at": manifest.get("created_at"),
                "git_sha": manifest.get("git_sha"),
                "horizons": manifest.get("horizons") or [],
                "metrics": manifest.get("metrics") or {},
                "promotion": manifest.get("promotion"),
                "has_manifest": bool(manifest),
                "current": path.name == current.get("version"),
                "previous": path.name == current.get("previous"),
            }
        )
    return {
        "current": current.get("version") or (LEGACY if legacy_available() else None),
        "previous": current.get("previous"),
        "promoted_at": current.get("promoted_at"),
        "legacy_available": legacy_available(),
        "items": items,
    }


def prune(keep: int = KEEP_VERSIONS) -> list[str]:
    current = read_current() or {}
    protected = {current.get("version"), current.get("previous")}
    removed = []
    for index, path in enumerate(_version_dirs()):
        if index < keep or path.name in protected:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path.name)
    return removed


def copy_forward(src_root: Path, dst_root: Path, horizons: list[int]) -> list[int]:
    """Copy incumbent artifacts for horizons this run did not train, so a promoted
    version stays complete."""
    copied = []
    for horizon in horizons:
        ensemble = src_root / f"ensemble_h{horizon}.json"
        if not ensemble.exists() or (dst_root / ensemble.name).exists():
            continue
        dst_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ensemble, dst_root / ensemble.name)
        pca_src = src_root / f"pca_h{horizon}.joblib"
        if pca_src.exists():
            shutil.copy2(pca_src, dst_root / pca_src.name)
        for arch_dir in src_root.iterdir():
            source = arch_dir / f"h{horizon}"
            if arch_dir.is_dir() and arch_dir.name != "versions" and source.is_dir():
                shutil.copytree(source, dst_root / arch_dir.name / f"h{horizon}", dirs_exist_ok=True)
        copied.append(horizon)
    return copied


# -- promotion gate -----------------------------------------------------------

def _test_ic(ensemble: dict[str, Any] | None) -> float | None:
    if not ensemble:
        return None
    value = ((ensemble.get("ensemble") or {}).get("test") or {}).get("ic")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def horizon_gate(
    horizon: int,
    ensemble: dict[str, Any] | None,
    incumbent: dict[str, Any] | None,
    tolerance: float = IC_TOLERANCE,
) -> list[str]:
    """Reasons a single horizon fails the gate (empty list = passes): test IC must stay within
    ``tolerance`` of the incumbent and beat the random-walk and equal-weight baselines."""
    reasons: list[str] = []
    if not ensemble or ensemble.get("selection") == "baseline":
        return [f"h{horizon}: no trained ensemble"]
    ic = _test_ic(ensemble)
    if ic is None:
        return [f"h{horizon}: missing test IC"]
    incumbent_ic = _test_ic(incumbent)
    if incumbent_ic is not None and ic < incumbent_ic - tolerance:
        reasons.append(f"h{horizon}: test IC {ic:.4f} < incumbent {incumbent_ic:.4f} - {tolerance}")
    baselines = ensemble.get("baselines") or {}
    rw_ic = float((baselines.get("random_walk") or {}).get("ic") or 0.0)
    if ic <= rw_ic:
        reasons.append(f"h{horizon}: test IC {ic:.4f} does not beat random walk {rw_ic:.4f}")
    ew = baselines.get("equal_weight") or {}
    if ew.get("ic") is not None and ic < float(ew["ic"]) - 1e-9:
        reasons.append(f"h{horizon}: test IC {ic:.4f} below equal-weight {float(ew['ic']):.4f}")
    return reasons


def promotion_gate(
    candidate: dict[int, dict[str, Any]],
    incumbent: dict[int, dict[str, Any] | None],
    tolerance: float = IC_TOLERANCE,
) -> tuple[bool, list[str]]:
    """All-horizons view of :func:`horizon_gate` (True only if every horizon passes)."""
    if not candidate:
        return False, ["no horizons trained"]
    reasons: list[str] = []
    for horizon, ensemble in sorted(candidate.items()):
        reasons.extend(horizon_gate(horizon, ensemble, incumbent.get(horizon), tolerance))
    return not reasons, reasons


UNIVERSE_COVERAGE_MIN = 0.9


def manifest_universe(manifest: dict[str, Any] | None) -> list[str]:
    """Symbols a version was trained on: recorded list, else the config's symbols/preset."""
    if not manifest:
        return []
    if manifest.get("universe_symbols"):
        return sorted(manifest["universe_symbols"])
    config = manifest.get("config") or {}
    if config.get("symbols"):
        return sorted(str(s).upper() for s in config["symbols"])
    preset = config.get("preset")
    lists = {
        "deep": settings.deep_universe_list,
        "standard": settings.standard_universe_list,
        "fast": settings.fast_universe_list,
    }
    return sorted(lists.get(preset, []))


def universe_comparable(candidate: list[str], incumbent: list[str]) -> tuple[bool, float]:
    """True when the candidate covers at least UNIVERSE_COVERAGE_MIN of the incumbent's symbols
    (unknown universes on either side are treated as comparable)."""
    if not candidate or not incumbent:
        return True, 1.0
    coverage = len(set(candidate) & set(incumbent)) / len(set(incumbent))
    return coverage >= UNIVERSE_COVERAGE_MIN, coverage


def drop_horizon(root: Path, horizon: int) -> None:
    """Remove one horizon's artifacts (ensemble file + every <arch>/h<N> + pca) from a version."""
    (root / f"ensemble_h{horizon}.json").unlink(missing_ok=True)
    (root / f"pca_h{horizon}.joblib").unlink(missing_ok=True)
    for arch_dir in root.iterdir():
        target = arch_dir / f"h{horizon}"
        if arch_dir.is_dir() and target.is_dir():
            shutil.rmtree(target, ignore_errors=True)


# -- feature drift ------------------------------------------------------------

def feature_quantiles(values: np.ndarray, cols: list[str], max_rows: int = 200_000) -> dict[str, Any]:
    """Decile edges and the training share of rows in each resulting bin (ties collapse
    edges, so the expected shares are stored rather than assumed to be 10%)."""
    if values.size == 0:
        return {}
    if len(values) > max_rows:
        index = np.random.default_rng(0).choice(len(values), max_rows, replace=False)
        values = values[index]
    output: dict[str, Any] = {}
    for column_index, column in enumerate(cols):
        column_values = values[:, column_index].astype(np.float64)
        column_values = column_values[np.isfinite(column_values)]
        if len(column_values) < 50:
            continue
        edges = np.unique(np.quantile(column_values, QUANTILES))
        counts = np.bincount(np.searchsorted(edges, column_values, side="right"), minlength=len(edges) + 1)
        output[column] = {
            "edges": [round(float(e), 8) for e in edges],
            "expected": [round(float(c) / len(column_values), 6) for c in counts],
        }
    return output


def psi(edges: list[float], expected: list[float], values: np.ndarray, eps: float = 1e-4) -> float | None:
    values = np.asarray(values, dtype=np.float64)
    values = values[np.isfinite(values)]
    if len(values) < 20 or len(expected) != len(edges) + 1:
        return None
    counts = np.bincount(np.searchsorted(np.asarray(edges), values, side="right"), minlength=len(edges) + 1)
    actual = np.clip(counts / len(values), eps, None)
    base = np.clip(np.asarray(expected, dtype=np.float64), eps, None)
    return float(np.sum((actual - base) * np.log(actual / base)))
