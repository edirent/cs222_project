import time

try:
    from . import data_fetcher as fetcher
except ImportError:
    import data_fetcher as fetcher


# TODO: (1) create function that takes in two orderbooks (maybe best prices) for the two sides of the binary event and analyze it for arb opportunities
def get_cross_exchange_info(kalshi_orderbook, polymarket_orderbook):
    """
    Requires that kalshi orderbook and polymarket orderbook are for the same event, opposite outcomes.
    E.g. polymarket for nba game YES: Nuggets, kalshi for the same nba game: YES: Timberwolves
    or polymarket for yes timberwolves
    """

    if kalshi_orderbook == None or polymarket_orderbook == None:
        return -1, -1, -1
    if "no_dollars" not in kalshi_orderbook or "asks" not in polymarket_orderbook:
        return -1, -1, -1
    if (
        len(kalshi_orderbook["no_dollars"]) == 0
        or len(polymarket_orderbook["asks"]) == 0
    ):
        return -1, -1, -1

    # kalshi's orderbook is a little weird, but the idea is that if the yes_prices are
    # the bids and 1-no_price is the ask. Thus, the bid is the last element of the yes_prices
    # and the ask is 1 - the last element of the no_prices
    # Polymarket's orderbook is standard bid/ask
    # basic idea: Look at the two asks; if summed together < 1, it is an opportunity
    kalshi_ask = 1 - float(
        kalshi_orderbook["no_dollars"][-1][0]
    )  # important: this is still the YES price
    polymarket_ask = float(polymarket_orderbook["asks"][-1]["price"])

    return kalshi_ask, polymarket_ask, kalshi_ask + polymarket_ask


# function that constantly reads in market data and uses above function to generate outputs
def find_cross_exchange_arb(kalshi_market, polymarket, polymarket_outcome):
    kalshi, poly, price_sum = get_cross_exchange_info(
        fetcher.get_orderbook_Kalshi(kalshi_market),
        fetcher.get_orderbook_Polymarket(polymarket, polymarket_outcome),
    )
    message = f"Monitoring: KALSHI: {kalshi}, POLYMARKET: {poly}, SUM: {price_sum}"

    if price_sum < 1:
        message = f"(Opportunity Found: BUY KALSHI: {kalshi}, BUY POLYMARKET: {poly}, SUM: {price_sum})"
    if price_sum < 0:
        message = "Market Closed or no asks available"
    return {"message": message, "sum": price_sum}


if __name__ == "__main__":
    while True:
        # CHANGE THESE TO WHATEVER IS NEEDED
        print(
            find_cross_exchange_arb(
                kalshi_market="KXNBAGAME-26APR21HOULAL-HOU",
                polymarket="nba-hou-lal-2026-04-21",
                polymarket_outcome="Lakers",
            )["message"]
        )
        time.sleep(1)

# TODO: Maybe write crypto arb 15 minute, pulling information from CF Benchmarks (need to be super fast)

# TODO: Could create websockets connection instead for faster updates

# TODO: Filter opportunities based off liquidity and net of fees
