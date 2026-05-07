import csv
import html
import json
import math
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parents[1]
HELIX_ROOT = PROJECT_ROOT / "Helix"
ENGINE_BIN = HELIX_ROOT / "cpp_engine" / "build" / "helix_engine_main"
DEFAULT_REPLAY = "data/replay/btc_l2_mini.csv"
DEFAULT_TRADES = "data/replay/btc_trades_mini.csv"
LAST_RUN_ID: str | None = None


class HelixBacktestRequest(BaseModel):
    mode: Literal["taker", "maker", "no_actions"] = "taker"
    replay: str = DEFAULT_REPLAY
    trades: str | None = DEFAULT_TRADES
    initialCapital: float = Field(default=10000, gt=0)
    notional: float = Field(default=200, gt=0)
    intervalMs: int = Field(default=5, ge=1)
    maxActions: int = Field(default=4000, ge=1)
    makerTtlMs: int = Field(default=2000, ge=1)
    advHorizonMs: int = Field(default=100, ge=1)
    advFatalMissing: bool = False


def get_alpha_payload() -> dict[str, Any]:
    return {
        "code": "\n".join(
            [
                "helix_engine_main <replay.csv> \\",
                "  --trades <trades.csv> \\",
                "  --demo_only \\",
                "  --demo_notional <notional> \\",
                "  --demo_interval_ms <interval> \\",
                "  --demo_max <max_actions> \\",
                "  --rules_config config/venue_rules.yaml \\",
                "  --latency_fit config/latency_fit.json",
            ]
        ),
        "engine": {
            "root": str(HELIX_ROOT),
            "binary": str(ENGINE_BIN),
            "binaryExists": ENGINE_BIN.exists(),
        },
        "datasets": list_datasets(),
        "defaults": {
            "mode": "taker",
            "replay": DEFAULT_REPLAY,
            "trades": DEFAULT_TRADES,
            "initialCapital": 10000,
            "notional": 200,
            "intervalMs": 5,
            "maxActions": 4000,
            "makerTtlMs": 2000,
            "advHorizonMs": 100,
        },
    }


def run_helix_backtest(request: HelixBacktestRequest) -> dict[str, Any]:
    if not HELIX_ROOT.exists():
        raise HTTPException(status_code=500, detail="Helix directory was not found.")

    build_result = ensure_engine_binary()
    replay_path = resolve_helix_path(request.replay)
    trades_path = resolve_helix_path(request.trades) if request.trades else None
    run_id = f"ui_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"

    cmd = [
        str(ENGINE_BIN),
        str(replay_path),
        "--run_id",
        run_id,
        "--rules_config",
        "config/venue_rules.yaml",
        "--latency_fit",
        "config/latency_fit.json",
        "--venue",
        "BYBIT",
        "--symbol",
        "BTCUSDT",
    ]
    if trades_path is not None:
        cmd.extend(["--trades", str(trades_path)])

    if request.mode == "no_actions":
        cmd.append("--no_actions")
    elif request.mode == "maker":
        cmd.extend(
            [
                "--demo_only",
                "--maker_demo",
                "--maker_notional",
                str(request.notional),
                "--maker_interval_ms",
                str(request.intervalMs),
                "--maker_max",
                str(request.maxActions),
                "--maker_ttl_ms",
                str(request.makerTtlMs),
                "--adv_horizon_ms",
                str(request.advHorizonMs),
                "--adv_fatal_missing",
                "1" if request.advFatalMissing else "0",
            ]
        )
    else:
        cmd.extend(
            [
                "--demo_only",
                "--demo_notional",
                str(request.notional),
                "--demo_interval_ms",
                str(request.intervalMs),
                "--demo_max",
                str(request.maxActions),
                "--adv_fatal_missing",
                "0",
            ]
        )

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            cmd,
            cwd=HELIX_ROOT,
            text=True,
            capture_output=True,
            check=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=504,
            detail={
                "message": "Helix run timed out.",
                "stderr": tail_text(exc.stderr or ""),
                "stdout": tail_text(exc.stdout or ""),
            },
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "Helix run failed.",
                "returncode": exc.returncode,
                "stderr": tail_text(exc.stderr),
                "stdout": tail_text(exc.stdout),
                "command": display_command(cmd),
            },
        ) from exc

    duration_ms = int((time.perf_counter() - started) * 1000)
    run_dir = HELIX_ROOT / "runs" / run_id
    metrics_path = run_dir / "metrics.json"
    fills_path = run_dir / "fills.csv"
    if not metrics_path.exists():
        raise HTTPException(status_code=500, detail="Helix did not write metrics.json.")

    metrics_raw = json.loads(metrics_path.read_text())
    chart_data = chart_data_from_fills(fills_path, request.initialCapital)
    response = {
        "metrics": normalize_metrics(metrics_raw, request.initialCapital),
        "chartData": chart_data,
        "run": {
            "engine": "helix",
            "runId": run_id,
            "mode": request.mode,
            "replay": relative_to_helix(replay_path),
            "trades": relative_to_helix(trades_path) if trades_path else None,
            "metricsPath": str(metrics_path),
            "fillsPath": str(fills_path),
            "durationMs": duration_ms,
            "command": display_command(cmd),
            "stderrTail": tail_text(completed.stderr),
            "stdoutTail": tail_text(completed.stdout),
            "build": build_result,
        },
        "rawMetrics": metrics_raw,
        "fillsPreview": preview_fills(fills_path),
    }

    global LAST_RUN_ID
    LAST_RUN_ID = run_id
    return response


def render_report(run_id: str | None = None) -> str:
    selected_run_id = run_id or LAST_RUN_ID or latest_run_id()
    if not selected_run_id:
        return "<html><body><h1>No Helix run yet</h1></body></html>"

    run_dir = HELIX_ROOT / "runs" / selected_run_id
    metrics_path = run_dir / "metrics.json"
    fills_path = run_dir / "fills.csv"
    if not metrics_path.exists():
        raise HTTPException(status_code=404, detail=f"Run not found: {selected_run_id}")

    metrics = json.loads(metrics_path.read_text())
    rows = "".join(
        f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(json.dumps(value))}</td></tr>"
        for key, value in metrics.items()
    )
    fills = preview_fills(fills_path, limit=25)
    fill_headers = fills[0].keys() if fills else []
    fill_header_html = "".join(f"<th>{html.escape(col)}</th>" for col in fill_headers)
    fill_rows_html = "".join(
        "<tr>"
        + "".join(f"<td>{html.escape(str(row.get(col, '')))}</td>" for col in fill_headers)
        + "</tr>"
        for row in fills
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Helix Report {html.escape(selected_run_id)}</title>
  <style>
    body {{ background: #101214; color: #eceff3; font-family: Arial, sans-serif; margin: 32px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 18px 0 32px; }}
    th, td {{ border: 1px solid #30363d; padding: 8px 10px; text-align: left; font-size: 13px; }}
    th {{ background: #161b22; color: #f6c15c; }}
    code {{ color: #71d391; }}
  </style>
</head>
<body>
  <h1>Helix Backtest Report</h1>
  <p>Run ID: <code>{html.escape(selected_run_id)}</code></p>
  <p>Metrics: <code>{html.escape(str(metrics_path))}</code></p>
  <p>Fills: <code>{html.escape(str(fills_path))}</code></p>
  <h2>Metrics</h2>
  <table>{rows}</table>
  <h2>Fills Preview</h2>
  <table><thead><tr>{fill_header_html}</tr></thead><tbody>{fill_rows_html}</tbody></table>
</body>
</html>"""


def ensure_engine_binary() -> dict[str, Any]:
    if ENGINE_BIN.exists():
        return {"builtNow": False, "binary": str(ENGINE_BIN)}

    configure = subprocess.run(
        ["cmake", "-S", "cpp_engine", "-B", "cpp_engine/build"],
        cwd=HELIX_ROOT,
        text=True,
        capture_output=True,
        timeout=120,
    )
    if configure.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "Failed to configure Helix CMake build.",
                "stderr": tail_text(configure.stderr),
                "stdout": tail_text(configure.stdout),
            },
        )

    build = subprocess.run(
        ["cmake", "--build", "cpp_engine/build", "-j", str(max(1, os.cpu_count() or 1))],
        cwd=HELIX_ROOT,
        text=True,
        capture_output=True,
        timeout=180,
    )
    if build.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "Failed to build Helix engine.",
                "stderr": tail_text(build.stderr),
                "stdout": tail_text(build.stdout),
            },
        )
    return {
        "builtNow": True,
        "binary": str(ENGINE_BIN),
        "stdout": tail_text(configure.stdout + "\n" + build.stdout),
        "stderr": tail_text(configure.stderr + "\n" + build.stderr),
    }


def list_datasets() -> dict[str, list[dict[str, Any]]]:
    replay_dir = HELIX_ROOT / "data" / "replay"
    replays: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    if not replay_dir.exists():
        return {"replays": replays, "trades": trades}

    for path in sorted(replay_dir.glob("*.csv")):
        info = {
            "path": relative_to_helix(path),
            "name": path.name,
            "sizeBytes": path.stat().st_size,
        }
        header = read_csv_header(path)
        if looks_like_trades(header):
            trades.append(info)
        elif looks_like_l2(header) and not path.name.startswith("bad_"):
            replays.append(info)
    return {"replays": replays, "trades": trades}


def resolve_helix_path(value: str | None) -> Path:
    if not value:
        raise HTTPException(status_code=400, detail="Missing Helix file path.")
    raw = Path(value)
    candidate = raw if raw.is_absolute() else HELIX_ROOT / raw
    resolved = candidate.resolve()
    helix_resolved = HELIX_ROOT.resolve()
    if resolved != helix_resolved and helix_resolved not in resolved.parents:
        raise HTTPException(status_code=400, detail="Path must stay inside the Helix directory.")
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=400, detail=f"Helix file does not exist: {value}")
    return resolved


def read_csv_header(path: Path) -> set[str]:
    try:
        with path.open(newline="") as file:
            reader = csv.reader(file)
            return {col.strip().lower() for col in next(reader, [])}
    except Exception:
        return set()


def looks_like_l2(header: set[str]) -> bool:
    return {"ts_ms", "seq", "prev_seq", "price", "size"}.issubset(header) and (
        "book_side" in header or "side" in header
    )


def looks_like_trades(header: set[str]) -> bool:
    return {"ts_ms", "side", "price", "size"}.issubset(header) and "prev_seq" not in header


def normalize_metrics(metrics: dict[str, Any], initial_capital: float) -> dict[str, Any]:
    net_total = safe_float(metrics.get("net_total"))
    max_drawdown = safe_float(metrics.get("max_drawdown"))
    sharpe_1s = safe_float(nested(metrics, "sharpe_1s", "sharpe"))
    sharpe_10s = safe_float(nested(metrics, "sharpe_10s", "sharpe"))
    fitness = sharpe_10s if math.isfinite(sharpe_10s) and sharpe_10s != 0 else sharpe_1s
    return {
        "pnlTotal": round(net_total, 4),
        "pnlPercent": round((net_total / initial_capital) * 100, 4),
        "maxDrawdown": round(max_drawdown, 4),
        "maxDrawdownPercent": round((max_drawdown / initial_capital) * 100, 4),
        "fitness": round(fitness, 4),
        "initialCapital": initial_capital,
        "fees": round(safe_float(metrics.get("fees")), 4),
        "gross": round(safe_float(metrics.get("gross")), 4),
        "realized": round(safe_float(metrics.get("realized")), 4),
        "unrealized": round(safe_float(metrics.get("unrealized")), 4),
        "turnover": round(safe_float(metrics.get("turnover")), 4),
        "fillRate": round(safe_float(metrics.get("fill_rate")) * 100, 4),
        "makerFillRate": round(safe_float(metrics.get("maker_fill_rate")) * 100, 4),
        "fillsTotal": int(safe_float(metrics.get("fills_total"))),
        "makers": int(safe_float(metrics.get("makers"))),
        "takers": int(safe_float(metrics.get("takers"))),
        "rejectsTotal": int(safe_float(metrics.get("rejects_total"))),
        "identityOk": bool(metrics.get("identity_ok", False)),
        "sharpe1s": round(sharpe_1s, 4),
        "sharpe10s": round(sharpe_10s, 4),
    }


def chart_data_from_fills(fills_path: Path, initial_capital: float, max_points: int = 700) -> list[dict[str, Any]]:
    points = [{"date": "start", "equity": round(initial_capital, 4)}]
    if not fills_path.exists():
        return points

    equity = initial_capital
    with fills_path.open(newline="") as file:
        reader = csv.DictReader(file)
        for row in reader:
            equity += safe_float(row.get("net"))
            ts_ms = int(safe_float(row.get("ts_ms")))
            label = format_ts_ms(ts_ms) if ts_ms > 0 else str(len(points))
            points.append({"date": label, "equity": round(equity, 4)})

    if len(points) <= max_points:
        return points
    stride = max(1, len(points) // max_points)
    sampled = points[::stride]
    if sampled[-1] != points[-1]:
        sampled.append(points[-1])
    return sampled


def preview_fills(fills_path: Path, limit: int = 10) -> list[dict[str, str]]:
    if not fills_path.exists():
        return []
    rows: list[dict[str, str]] = []
    with fills_path.open(newline="") as file:
        reader = csv.DictReader(file)
        for row in reader:
            rows.append(row)
            if len(rows) >= limit:
                break
    return rows


def latest_run_id() -> str | None:
    runs_dir = HELIX_ROOT / "runs"
    if not runs_dir.exists():
        return None
    candidates = [path for path in runs_dir.iterdir() if (path / "metrics.json").exists()]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0].name


def nested(payload: dict[str, Any], *keys: str) -> Any:
    current: Any = payload
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def safe_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        result = float(value)
        if math.isfinite(result):
            return result
        return 0.0
    except (TypeError, ValueError):
        return 0.0


def format_ts_ms(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def relative_to_helix(path: Path) -> str:
    return path.resolve().relative_to(HELIX_ROOT.resolve()).as_posix()


def display_command(cmd: list[str]) -> str:
    try:
        return " ".join(
            str(Path(part).resolve().relative_to(HELIX_ROOT.resolve())) if Path(part).is_absolute() else part
            for part in cmd
        )
    except Exception:
        return " ".join(cmd)


def tail_text(value: str | bytes | None, limit: int = 4000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode(errors="replace")
    return value[-limit:]
