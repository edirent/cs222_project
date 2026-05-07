from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

try:
    from . import data_analysis as analyze
    from . import data_fetcher as fetcher
    from .helix_adapter import (
        HelixBacktestRequest,
        get_alpha_payload,
        render_report,
        run_helix_backtest,
    )
    from .polymarket_backtest import (
        PolymarketBacktestRequest,
        get_market_payload,
        get_polymarket_payload,
        render_polymarket_report,
        run_polymarket_backtest,
    )
except ImportError:
    import data_analysis as analyze
    import data_fetcher as fetcher
    from helix_adapter import (
        HelixBacktestRequest,
        get_alpha_payload,
        render_report,
        run_helix_backtest,
    )
    from polymarket_backtest import (
        PolymarketBacktestRequest,
        get_market_payload,
        get_polymarket_payload,
        render_polymarket_report,
        run_polymarket_backtest,
    )

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def read_root():
    return {"message": "Hi"}


@app.get("/api/alpha")
def get_alpha():
    return get_alpha_payload()


@app.post("/api/backtest")
def run_backtest(request: HelixBacktestRequest):
    return run_helix_backtest(request)


@app.get("/api/report", response_class=HTMLResponse)
def get_report(run_id: str | None = None):
    return render_report(run_id)


@app.get("/api/polymarket/alpha")
def get_polymarket_alpha():
    return get_polymarket_payload()


@app.get("/api/polymarket/market/{market_slug}")
def get_polymarket_market(market_slug: str):
    return get_market_payload(market_slug)


@app.post("/api/polymarket/backtest")
def run_polymarket_naive_backtest(request: PolymarketBacktestRequest):
    return run_polymarket_backtest(request)


@app.get("/api/polymarket/report", response_class=HTMLResponse)
def get_polymarket_report(run_id: str | None = None):
    return render_polymarket_report(run_id)


@app.get("/polymarket/{event}")
def get_polymarket_info(event):
    """
    Returns the raw JSON info request for a polymarket event
    A polymarket event consists of different markets.

    NOTE: A polymarket EVENT is NOT a polymarket MARKET

    Parameters:
        market (str): Market Ticker to fetch the data for.
    """
    return fetcher.get_ticker_info_Polymarket(event)


@app.get("/kalshi/{series}")
def get_kalshi_info(series):
    """
    Returns the raw JSON info request for a kalshi series.
    A kalshi series consists of a multiple markets which can be bought or sold.

    NOTE: A SERIES (event) is NOT the same as a market.

    Parameters:
        series (str): Series Ticker to fetch the data for.
    """
    return fetcher.get_ticker_info_Kalshi(series)


@app.get("/polymarket/orderbook/{market}/{outcome}")
def get_polymarket_orderbook(market, outcome):
    """
    Returns the polymarket orderbook as a dictionary
    The orderbook will have "bids" and "asks" keys which will point to arrays.
    The elements of these arrays will be in this format:
    {"price": "0.1", "size": "240"}
    The last element of the array is the effective bid/ask.

    NOTE: Generally, this function should only be called in the frontend for displaying data.
    The frontend should not be handling any arbitrage computation. See get_cross_exchange_arb.

    Parameters:
        Market (str): Market to fetch the orderbook for. e.g. "nba-hou-lal-2026-04-21"
        Outcome (str): Outcome to fetch the orderbook for. e.g. "Lakers"
    """
    return fetcher.get_orderbook_Polymarket(market, outcome)


@app.get("/kalshi/orderbook/{market}")
def get_kalshi_orderbook(market):
    """
    Returns the kalshi orderbook as a dictionary
    The orderbook will have "yes_dollars" and "no_dollar" keys which will point to arrays.
    The elements of these arrays will be in this format:
    [0.1, 240], first element being price, second being volume.
    The price of the last entry of the "yes_dollars" is the bid.
    The 1 - price of last entry of the "no_dollars" is the ask.

    NOTE: Generally, this function should only be called in the frontend for displaying data.
    The frontend should not be handling any arbitrage computation. See get_cross_exchange_arb.

    Parameters:
        Market (str): Kalshi market (not series) to fetch the orderbook for. Will contain an outcome
        e.g. "KXNBAGAME-26APR21HOULAL-HOU"
    """
    return fetcher.get_orderbook_Kalshi(market)


@app.get("/cross_exchange_arb/kalshi/{k_market}/polymarket/{p_market}/{p_outcome}")
def get_cross_exchange_arb(k_market, p_market, p_outcome):
    """
    Returns {"message": message (string), "sum": price_sum (float)} for the cross-exchange calculated prices
    of the two markets/outcomes. "sum" will be negative iff the markets are closed or no asks are available.
    "message" will display the two asks for the different outcomes and will say whether there is an arbitrage opportunity

    NOTE: The function should ONLY be called with a binary, mutually exclusive outcome, where the kalshi and polymarkets specified
    are the OPPOSITE market. Otherwise the output is meaningless.

    E.g. two teams A vs B playing, call k_market for A wins, p_market + outcome for B wins

    Parameters:
        k_market (str): Kalshi market; e.g. "KXNBAGAME-26APR21HOULAL-HOU"
        p_market (str): Polymarket; e.g. "nba-hou-lal-2026-04-21"
        p_outcome (str): Polymarket outcome; e.g. "Lakers"
    """
    return analyze.find_cross_exchange_arb(k_market, p_market, p_outcome)


# testing at localhost:8000/docs
