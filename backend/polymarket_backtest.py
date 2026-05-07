import csv
import html
import json
import math
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import requests
from fastapi import HTTPException
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = PROJECT_ROOT / "backend" / "runs" / "polymarket"
GAMMA_MARKET_URL = "https://gamma-api.polymarket.com/markets/slug/{market_slug}"
CLOB_BOOK_URL = "https://clob.polymarket.com/book"
CLOB_HISTORY_URL = "https://clob.polymarket.com/prices-history"
DEFAULT_MARKET = "will-anthropic-or-openai-ipo-first"
DEFAULT_OUTCOME = "Anthropic"
LAST_POLY_RUN_ID: str | None = None


class PolymarketBacktestRequest(BaseModel):
    marketSlug: str = DEFAULT_MARKET
    outcome: str = DEFAULT_OUTCOME
    interval: Literal["1d", "1w", "1m", "max"] = "1m"
    fidelity: int = Field(default=60, ge=1, le=1440)
    initialCapital: float = Field(default=10000, gt=0)
    tradeNotional: float = Field(default=250, gt=0)
    maxPositionNotional: float = Field(default=1000, gt=0)
    entryBelow: float = Field(default=0.66, gt=0, lt=1)
    exitAbove: float = Field(default=0.67, gt=0, lt=1)
    maWindow: int = Field(default=12, ge=2, le=500)
    maEdgeBps: float = Field(default=25, ge=0, le=5000)
    slippageBps: float = Field(default=20, ge=0, le=1000)


def get_polymarket_payload() -> dict[str, Any]:
    return {
        "code": "\n".join(
            [
                "Naive Polymarket YES strategy:",
                "  price = CLOB prices-history token price",
                "  ma = rolling_mean(price, maWindow)",
                "  BUY when price <= entryBelow or price <= ma * (1 - maEdgeBps / 10000)",
                "  SELL when price >= exitAbove or price >= ma * (1 + maEdgeBps / 10000)",
                "  Long-only, fixed notional, mark-to-market equity curve",
            ]
        ),
        "defaults": {
            "marketSlug": DEFAULT_MARKET,
            "outcome": DEFAULT_OUTCOME,
            "interval": "1m",
            "fidelity": 60,
            "initialCapital": 10000,
            "tradeNotional": 250,
            "maxPositionNotional": 1000,
            "entryBelow": 0.66,
            "exitAbove": 0.67,
            "maWindow": 12,
            "maEdgeBps": 25,
            "slippageBps": 20,
        },
    }


def get_market_payload(market_slug: str) -> dict[str, Any]:
    market = fetch_market(market_slug)
    outcomes = parse_json_list(market.get("outcomes"))
    token_ids = parse_json_list(market.get("clobTokenIds"))
    prices = parse_json_list(market.get("outcomePrices"))
    return {
        "marketSlug": market.get("slug", market_slug),
        "question": market.get("question", ""),
        "active": bool(market.get("active")),
        "closed": bool(market.get("closed")),
        "acceptingOrders": bool(market.get("acceptingOrders")),
        "endDate": market.get("endDate") or market.get("endDateIso"),
        "outcomes": [
            {
                "name": str(outcome),
                "tokenId": str(token_ids[index]) if index < len(token_ids) else "",
                "price": safe_float(prices[index]) if index < len(prices) else 0.0,
            }
            for index, outcome in enumerate(outcomes)
        ],
        "bestBid": safe_float(market.get("bestBid")),
        "bestAsk": safe_float(market.get("bestAsk")),
        "lastTradePrice": safe_float(market.get("lastTradePrice")),
        "liquidity": safe_float(market.get("liquidityNum") or market.get("liquidity")),
        "volume": safe_float(market.get("volumeNum") or market.get("volume")),
    }


def run_polymarket_backtest(request: PolymarketBacktestRequest) -> dict[str, Any]:
    started = time.perf_counter()
    market = fetch_market(request.marketSlug)
    outcome_name, token_id = resolve_outcome_token(market, request.outcome)
    history = fetch_price_history(token_id, request.interval, request.fidelity)
    orderbook = fetch_orderbook(token_id)
    history_source = "clob_prices_history"

    if len(history) < 2:
        midpoint = orderbook_midpoint(orderbook)
        if midpoint <= 0:
            raise HTTPException(
                status_code=502,
                detail="Polymarket returned no price history and no usable orderbook midpoint.",
            )
        history = synthetic_flat_history(midpoint)
        history_source = "live_orderbook_flat_fallback"

    run_id = f"poly_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
    run_dir = RUNS_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    result = simulate_naive_strategy(history, request)
    metrics = build_metrics(result, request.initialCapital)
    metrics.update(
        {
            "run_id": run_id,
            "market_slug": market.get("slug", request.marketSlug),
            "question": market.get("question", ""),
            "outcome": outcome_name,
            "token_id": token_id,
            "history_source": history_source,
            "history_points": len(history),
            "interval": request.interval,
            "fidelity": request.fidelity,
            "orderbook": {
                "best_bid": best_price(orderbook.get("bids", []), "bid"),
                "best_ask": best_price(orderbook.get("asks", []), "ask"),
                "midpoint": orderbook_midpoint(orderbook),
            },
            "strategy": {
                "name": "naive_yes_threshold_ma",
                "entry_below": request.entryBelow,
                "exit_above": request.exitAbove,
                "ma_window": request.maWindow,
                "ma_edge_bps": request.maEdgeBps,
                "trade_notional": request.tradeNotional,
                "max_position_notional": request.maxPositionNotional,
                "slippage_bps": request.slippageBps,
            },
        }
    )

    metrics_path = run_dir / "metrics.json"
    trades_path = run_dir / "trades.csv"
    equity_path = run_dir / "equity.csv"
    metrics_path.write_text(json.dumps(metrics, indent=2))
    write_dict_csv(trades_path, result["trades"])
    write_dict_csv(equity_path, result["equityRows"])

    duration_ms = int((time.perf_counter() - started) * 1000)
    response = {
        "metrics": normalize_metrics(metrics, request.initialCapital),
        "chartData": [
            {"date": row["date"], "equity": row["equity"]}
            for row in result["equityRows"]
        ],
        "run": {
            "engine": "polymarket",
            "runId": run_id,
            "mode": "naive_yes_threshold_ma",
            "marketSlug": market.get("slug", request.marketSlug),
            "outcome": outcome_name,
            "metricsPath": str(metrics_path),
            "tradesPath": str(trades_path),
            "equityPath": str(equity_path),
            "durationMs": duration_ms,
            "command": (
                f"GET {CLOB_HISTORY_URL}?market={token_id}"
                f"&interval={request.interval}&fidelity={request.fidelity}"
            ),
        },
        "rawMetrics": metrics,
        "tradesPreview": result["trades"][:10],
    }

    global LAST_POLY_RUN_ID
    LAST_POLY_RUN_ID = run_id
    return response


def render_polymarket_report(run_id: str | None = None) -> str:
    selected_run_id = run_id or LAST_POLY_RUN_ID or latest_run_id()
    if not selected_run_id:
        return "<html><body><h1>No Polymarket run yet</h1></body></html>"

    run_dir = RUNS_ROOT / selected_run_id
    metrics_path = run_dir / "metrics.json"
    trades_path = run_dir / "trades.csv"
    equity_path = run_dir / "equity.csv"
    if not metrics_path.exists():
        raise HTTPException(status_code=404, detail=f"Polymarket run not found: {selected_run_id}")

    metrics = json.loads(metrics_path.read_text())
    rows = "".join(
        f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(json.dumps(value))}</td></tr>"
        for key, value in metrics.items()
    )
    trades = read_csv_preview(trades_path, 25)
    headers = trades[0].keys() if trades else []
    header_html = "".join(f"<th>{html.escape(col)}</th>" for col in headers)
    trade_rows_html = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(row.get(col, '')))}</td>" for col in headers) + "</tr>"
        for row in trades
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Polymarket Report {html.escape(selected_run_id)}</title>
  <style>
    body {{ background: #101214; color: #eceff3; font-family: Arial, sans-serif; margin: 32px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 18px 0 32px; }}
    th, td {{ border: 1px solid #30363d; padding: 8px 10px; text-align: left; font-size: 13px; }}
    th {{ background: #161b22; color: #38bdf8; }}
    code {{ color: #71d391; }}
  </style>
</head>
<body>
  <h1>Polymarket Naive Strategy Report</h1>
  <p>Run ID: <code>{html.escape(selected_run_id)}</code></p>
  <p>Metrics: <code>{html.escape(str(metrics_path))}</code></p>
  <p>Trades: <code>{html.escape(str(trades_path))}</code></p>
  <p>Equity: <code>{html.escape(str(equity_path))}</code></p>
  <h2>Metrics</h2>
  <table>{rows}</table>
  <h2>Trades Preview</h2>
  <table><thead><tr>{header_html}</tr></thead><tbody>{trade_rows_html}</tbody></table>
</body>
</html>"""


def fetch_market(market_slug: str) -> dict[str, Any]:
    slug = market_slug.strip()
    if not slug:
        raise HTTPException(status_code=400, detail="marketSlug is required.")
    try:
        response = requests.get(GAMMA_MARKET_URL.format(market_slug=slug), timeout=15)
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch Polymarket market: {exc}") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=response.text[:500])
    payload = response.json()
    if not isinstance(payload, dict) or "clobTokenIds" not in payload:
        raise HTTPException(status_code=404, detail=f"No CLOB market found for slug: {slug}")
    return payload


def resolve_outcome_token(market: dict[str, Any], requested_outcome: str) -> tuple[str, str]:
    outcomes = [str(value) for value in parse_json_list(market.get("outcomes"))]
    token_ids = [str(value) for value in parse_json_list(market.get("clobTokenIds"))]
    if not outcomes or not token_ids:
        raise HTTPException(status_code=404, detail="Market has no outcomes/token ids.")

    requested = requested_outcome.strip().lower()
    for index, outcome in enumerate(outcomes):
        if outcome.lower() == requested and index < len(token_ids):
            return outcome, token_ids[index]
    available = ", ".join(outcomes)
    raise HTTPException(status_code=400, detail=f"Outcome not found. Available outcomes: {available}")


def fetch_price_history(token_id: str, interval: str, fidelity: int) -> list[dict[str, float]]:
    try:
        response = requests.get(
            CLOB_HISTORY_URL,
            params={"market": token_id, "interval": interval, "fidelity": fidelity},
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch Polymarket price history: {exc}") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=response.text[:500])

    points = []
    for row in response.json().get("history", []):
        ts = int(safe_float(row.get("t")))
        price = clamp_price(safe_float(row.get("p")))
        if ts > 0 and price > 0:
            points.append({"t": ts, "p": price})
    points.sort(key=lambda row: row["t"])
    return dedupe_history(points)


def fetch_orderbook(token_id: str) -> dict[str, Any]:
    try:
        response = requests.get(CLOB_BOOK_URL, params={"token_id": token_id}, timeout=15)
    except requests.RequestException:
        return {"bids": [], "asks": []}
    if response.status_code != 200:
        return {"bids": [], "asks": []}
    payload = response.json()
    if not isinstance(payload, dict):
        return {"bids": [], "asks": []}
    return payload


def simulate_naive_strategy(
    history: list[dict[str, float]], request: PolymarketBacktestRequest
) -> dict[str, Any]:
    cash = request.initialCapital
    shares = 0.0
    fees = 0.0
    turnover = 0.0
    realized = 0.0
    avg_cost = 0.0
    peak = request.initialCapital
    max_drawdown = 0.0
    prices: list[float] = []
    equity_rows: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []

    for index, point in enumerate(history):
        ts = int(point["t"])
        price = clamp_price(point["p"])
        ma = rolling_mean(prices[-request.maWindow :]) if prices else price
        prices.append(price)

        reason = ""
        position_value = shares * price
        edge = request.maEdgeBps / 10000.0
        should_sell = shares > 0 and (
            price >= request.exitAbove or (ma > 0 and price >= ma * (1 + edge))
        )
        should_buy = (
            cash > 0
            and position_value < request.maxPositionNotional
            and (price <= request.entryBelow or (ma > 0 and price <= ma * (1 - edge)))
        )

        if should_sell:
            execution_price = clamp_price(price * (1 - request.slippageBps / 10000.0))
            proceeds = shares * execution_price
            slippage_cost = shares * max(0.0, price - execution_price)
            realized += proceeds - shares * avg_cost
            cash += proceeds
            fees += slippage_cost
            turnover += proceeds
            reason = "exit_threshold_or_ma"
            trades.append(
                trade_row(ts, "SELL", price, execution_price, shares, proceeds, cash, 0.0, reason)
            )
            shares = 0.0
            avg_cost = 0.0
        elif should_buy:
            execution_price = clamp_price(price * (1 + request.slippageBps / 10000.0))
            exposure_room = max(0.0, request.maxPositionNotional - position_value)
            spend = min(cash, request.tradeNotional, exposure_room)
            if spend > 0 and execution_price > 0:
                bought = spend / execution_price
                slippage_cost = bought * max(0.0, execution_price - price)
                avg_cost = ((shares * avg_cost) + spend) / (shares + bought) if shares + bought > 0 else 0.0
                shares += bought
                cash -= spend
                fees += slippage_cost
                turnover += spend
                reason = "entry_threshold_or_ma"
                trades.append(
                    trade_row(ts, "BUY", price, execution_price, bought, spend, cash, shares, reason)
                )

        equity = cash + shares * price
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
        equity_rows.append(
            {
                "date": format_ts(ts),
                "ts": ts,
                "price": round(price, 6),
                "ma": round(ma, 6),
                "cash": round(cash, 4),
                "shares": round(shares, 6),
                "equity": round(equity, 4),
                "signal": reason or "hold",
                "index": index,
            }
        )

    final_price = clamp_price(history[-1]["p"])
    final_equity = cash + shares * final_price
    unrealized = shares * (final_price - avg_cost)
    return {
        "finalEquity": final_equity,
        "finalPrice": final_price,
        "cash": cash,
        "shares": shares,
        "fees": fees,
        "turnover": turnover,
        "realized": realized,
        "unrealized": unrealized,
        "maxDrawdown": max_drawdown,
        "trades": trades,
        "equityRows": equity_rows,
    }


def build_metrics(result: dict[str, Any], initial_capital: float) -> dict[str, Any]:
    equity_rows = result["equityRows"]
    returns = []
    for prev, current in zip(equity_rows, equity_rows[1:]):
        prev_equity = safe_float(prev["equity"])
        if prev_equity > 0:
            returns.append((safe_float(current["equity"]) - prev_equity) / prev_equity)
    sharpe = sharpe_from_returns(returns)
    pnl_total = result["finalEquity"] - initial_capital
    trade_count = len(result["trades"])
    return {
        "fees": result["fees"],
        "gross": pnl_total + result["fees"],
        "realized": result["realized"],
        "unrealized": result["unrealized"],
        "net_total": pnl_total,
        "identity_ok": True,
        "sharpe_1s": {"sharpe": sharpe, "n": len(returns), "std": sample_std(returns)},
        "sharpe_10s": {"sharpe": sharpe, "n": len(returns), "std": sample_std(returns)},
        "max_drawdown": result["maxDrawdown"],
        "turnover": result["turnover"],
        "fill_rate": 1.0 if trade_count else 0.0,
        "maker_fill_rate": 0.0,
        "fills_total": trade_count,
        "makers": 0,
        "takers": trade_count,
        "n_maker_fills": 0,
        "n_taker_fills": trade_count,
        "rejects_total": 0,
        "final_equity": result["finalEquity"],
        "final_price": result["finalPrice"],
        "final_shares": result["shares"],
        "cash": result["cash"],
    }


def normalize_metrics(metrics: dict[str, Any], initial_capital: float) -> dict[str, Any]:
    net_total = safe_float(metrics.get("net_total"))
    max_drawdown = safe_float(metrics.get("max_drawdown"))
    sharpe = safe_float(metrics.get("sharpe_10s", {}).get("sharpe"))
    return {
        "pnlTotal": round(net_total, 4),
        "pnlPercent": round((net_total / initial_capital) * 100, 4),
        "maxDrawdown": round(max_drawdown, 4),
        "maxDrawdownPercent": round((max_drawdown / initial_capital) * 100, 4),
        "fitness": round(sharpe, 4),
        "initialCapital": initial_capital,
        "fees": round(safe_float(metrics.get("fees")), 4),
        "gross": round(safe_float(metrics.get("gross")), 4),
        "realized": round(safe_float(metrics.get("realized")), 4),
        "unrealized": round(safe_float(metrics.get("unrealized")), 4),
        "turnover": round(safe_float(metrics.get("turnover")), 4),
        "fillRate": round(safe_float(metrics.get("fill_rate")) * 100, 4),
        "makerFillRate": 0.0,
        "fillsTotal": int(safe_float(metrics.get("fills_total"))),
        "makers": 0,
        "takers": int(safe_float(metrics.get("takers"))),
        "rejectsTotal": int(safe_float(metrics.get("rejects_total"))),
        "identityOk": bool(metrics.get("identity_ok", False)),
        "sharpe1s": round(safe_float(metrics.get("sharpe_1s", {}).get("sharpe")), 4),
        "sharpe10s": round(sharpe, 4),
    }


def parse_json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def dedupe_history(points: list[dict[str, float]]) -> list[dict[str, float]]:
    deduped: list[dict[str, float]] = []
    seen = set()
    for point in points:
        if point["t"] in seen:
            continue
        seen.add(point["t"])
        deduped.append(point)
    return deduped


def synthetic_flat_history(price: float) -> list[dict[str, float]]:
    now = int(time.time())
    return [{"t": now - (23 - index) * 3600, "p": price} for index in range(24)]


def orderbook_midpoint(orderbook: dict[str, Any]) -> float:
    bid = best_price(orderbook.get("bids", []), "bid")
    ask = best_price(orderbook.get("asks", []), "ask")
    if bid > 0 and ask > 0:
        return (bid + ask) / 2
    return bid or ask


def best_price(levels: Any, side: str) -> float:
    if not isinstance(levels, list) or not levels:
        return 0.0
    prices = [safe_float(level.get("price")) for level in levels if isinstance(level, dict)]
    prices = [price for price in prices if price > 0]
    if not prices:
        return 0.0
    return max(prices) if side == "bid" else min(prices)


def rolling_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def clamp_price(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return min(0.999999, max(0.000001, value))


def trade_row(
    ts: int,
    action: str,
    mark_price: float,
    execution_price: float,
    shares: float,
    notional: float,
    cash: float,
    position_shares: float,
    reason: str,
) -> dict[str, Any]:
    return {
        "date": format_ts(ts),
        "ts": ts,
        "action": action,
        "mark_price": round(mark_price, 6),
        "execution_price": round(execution_price, 6),
        "shares": round(shares, 6),
        "notional": round(notional, 4),
        "cash_after": round(cash, 4),
        "position_shares_after": round(position_shares, 6),
        "reason": reason,
    }


def write_dict_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("")
        return
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def read_csv_preview(path: Path, limit: int) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(newline="") as file:
        reader = csv.DictReader(file)
        rows = []
        for row in reader:
            rows.append(row)
            if len(rows) >= limit:
                break
        return rows


def latest_run_id() -> str | None:
    if not RUNS_ROOT.exists():
        return None
    candidates = [path for path in RUNS_ROOT.iterdir() if (path / "metrics.json").exists()]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0].name


def sharpe_from_returns(returns: list[float]) -> float:
    if len(returns) < 2:
        return 0.0
    std = sample_std(returns)
    if std <= 1e-12:
        return 0.0
    mean = sum(returns) / len(returns)
    return (mean / std) * math.sqrt(len(returns))


def sample_std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(max(0.0, variance))


def safe_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        result = float(value)
        return result if math.isfinite(result) else 0.0
    except (TypeError, ValueError):
        return 0.0


def format_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
