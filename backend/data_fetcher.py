import requests
import json


# Function created from code in the kalshi documentation
def get_ticker_info_Kalshi(ticker):
    """
    Displays the ticker info for a kalshi series, given its ticker.

    Parameters:
        ticker (str): Series ticker to fetch the data for
    Raises:
        ValueError: If no markets are found (ticker series is closed)
    Returns:
        dict: The json response from the ticker request
    """
    markets_url = f"https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker={ticker}&status=open"
    markets_response = requests.get(markets_url)
    markets_data = markets_response.json()

    if not markets_data["markets"]:
        raise ValueError(
            "No open markets found. Try removing status=open or choose another series."
        )

    print(f"\nOpen Market Tickers: ")
    for market in markets_data["markets"]:
        print(market["ticker"])

    print(f"\nActive markets in {ticker} series:")
    for market in markets_data["markets"]:
        print(f"- {market['ticker']}: {market['title']}")
        print(f"  Event: {market['event_ticker']}")
        print(
            f"  Yes BID Price: ${market['yes_bid_dollars']} | Volume: {market['volume_fp']}"
        )
        print()

    # Get details for a specific event if you have its ticker
    if markets_data["markets"]:
        # get details for the first market's event
        event_ticker = markets_data["markets"][0]["event_ticker"]
        event_url = (
            f"https://api.elections.kalshi.com/trade-api/v2/events/{event_ticker}"
        )
        event_response = requests.get(event_url)
        event_data = event_response.json()

        print(f"Event Details:")
        print(f"Title: {event_data['event']['title']}")
        print(f"Category: {event_data['event']['category']}")
    return markets_data


# Function created from code in the kalshi documentation
def get_orderbook_Kalshi(market_ticker, levels=10, print_info=False):
    """
    Displays the orderbook info for a kalshi market, given its ticker. (Market is within a series)
    Assumes that the market_ticker is a valid, open market.
    NOTE THAT KALSHI ONLY SHOWS BIDS; ASKS ARE EQUIVALENT TO THE BIDS FOR "NO" (the other outcome)
    Parameters:
        market_ticker (str): Market Ticker to fetch the data for
        levels (int): Orderbook depth (TODO: FIX TO START AT L1 INSTEAD OF MIN/MAX)
    Returns:
        dict: The json response from the ticker request
    """
    orderbook_url = f"https://api.elections.kalshi.com/trade-api/v2/markets/{market_ticker}/orderbook"

    orderbook_response = requests.get(orderbook_url)
    orderbook_data = orderbook_response.json()
    if print_info:
        print(f"\nOrderbook for {market_ticker}:")
        print("YES BIDS:")
        for price_dollars, count_fp in orderbook_data["orderbook_fp"]["yes_dollars"][
            -levels:
        ]:
            print(f"  Price: ${price_dollars}, Quantity: {count_fp}")

        print("\nNO BIDS:")
        for price_dollars, count_fp in orderbook_data["orderbook_fp"]["no_dollars"][
            -levels:
        ]:
            print(f"  Price: ${price_dollars}, Quantity: {count_fp}")
    return orderbook_data["orderbook_fp"]


def get_ticker_info_Polymarket(event_name):
    """
    Get the info for an EVENT (not a market). An event contains many markets.

    Parameters:
        event_name (str): The name (slug) of the event.
    """
    event_url = f"https://gamma-api.polymarket.com/events/slug/{event_name}"

    event_response = requests.get(event_url)

    event_data = event_response.json()

    print("Polymarket Responses: ===================================================")
    print(event_data["title"])
    print(event_data["description"])
    num_markets = len(event_data["markets"])
    for i in range(num_markets):
        print(f"Market: {event_data["markets"][i]["question"]}")
        print(
            f"Market slug (Use this to get orderbook): {event_data["markets"][i]["slug"]}"
        )
        print(f"Outcomes: {event_data["markets"][i]["outcomes"]}")
        print(f"Outcome prices: {event_data["markets"][0]["outcomePrices"]}")
        print(
            "========================================================================="
        )
    return event_data


def get_orderbook_Polymarket(market_name, outcome, levels=10, print_info=False):
    # the orderbook requires a specific token ID, notice here I call /markets/ instead of /events/
    market_url = f"https://gamma-api.polymarket.com/markets/slug/{market_name}"

    markets_data = requests.get(market_url).json()

    if "clobTokenIds" not in markets_data or "outcomes" not in markets_data:
        print("Market does not exist")
        return None

    # the ids are actually an array but stored as a json string, use json.loads to parse it
    clobTokenIds = json.loads(markets_data["clobTokenIds"])
    outcomes = json.loads(markets_data["outcomes"])

    for i in range(len(clobTokenIds)):
        if outcomes[i] == outcome:
            tokenID = clobTokenIds[i]
            break

    orderbook_url = f"https://clob.polymarket.com/book?token_id={tokenID}"

    orderbook = requests.get(orderbook_url).json()
    if print_info:
        print(
            "Polymarket Orderbook: ==================================================="
        )
        print(f"TokenID: {tokenID}")
        print(f"Orderbook for outcome {outcomes[i]}: ")
        # bids = vector of {"price": " ", "size": " "}
        for bid in orderbook["bids"][:levels]:
            print(f"Bids Price: {bid['price']}, Quantity: {bid['size']}")

        print("\n")
        # asks = vector of {price: " ", "size": " "}
        for ask in orderbook["asks"][:levels]:
            print(f"Asks Price: {ask['price']}, Quantity: {ask['size']}")

        print(
            "========================================================================="
        )

    result = {"bids": orderbook["bids"], "asks": orderbook["asks"]}
    return result


if __name__ == "__main__":
    # example, get ticker for series: Will openai or anthropic IPO first
    get_ticker_info_Kalshi("KXOAIANTH")

    get_ticker_info_Polymarket("will-anthropic-or-openai-ipo-first")

    # Get orderbook for anthropic market
    get_orderbook_Kalshi("KXOAIANTH-40-ANTH", 15)

    # Get orderbook fro openAI market
    kalshi_data = get_orderbook_Kalshi("KXOAIANTH-40-OAI", 10)
    # with open("./testing/kalshidata.json", "w") as file:
    #     json.dump(kalshi_data, file, indent=4)

    polymarket_data = get_orderbook_Polymarket(
        "will-anthropic-or-openai-ipo-first", outcome="OpenAI"
    )
    # with open("./testing/polymarketdata.json", "w") as file:
    #     json.dump(polymarket_data, file, indent=4)

    print(polymarket_data)
