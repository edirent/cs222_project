1. To Install Python Requirements in venv:
RUN: pip install -r requirements.txt

## Important: The event is different from the market:

### To get a market for kalshi:

Go to the website, under that specific event/market look under "timeline and payout"

- To get info for the event, use the event id
- To get orderbook, use market id.

### To get the EVENT for polymarket

Go to the url, and the event is the last part after the "event/" or the last "/" if "event" does not exist.

e.g. for

https://polymarket.com/sports/nba/nba-phi-bos-2026-04-21

The event is nba-phi-bos-2026-04-21

Use this to get info. 
- To get orderbook, we need to get the MARKET
- Use get ticker info to get the markets under the event, and find the desired market slug and outcomes. 
- Use these in conjunction with the event to get the orderbook.

e.g. from the previous example, we can see that one of the many markets is named "76ers vs. Celtics".

Inspecting this market, we have 

- slug = "nba-phi-bos-2026-04-21" 
- outcomes = [\"76ers\", \"Celtics\"]

Use market="nba-phi-bos-2026-04-21" and outcome="76ers" to get orderbook from the example market for "76ers".

Here, the market slug happens to be the same as the event slug. 
**Note this is not always the case.**

For example, for a different market under the same event:

Question: Jayson Tatum: Rebounds O/U 9.5

slug = "nba-phi-bos-2026-04-21-rebounds-jayson-tatum-9pt5"

outcomes = ["Yes", "No"]

