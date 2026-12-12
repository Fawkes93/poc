# POC

Hourly XAUUSD book. A model reads last week's value area and the nearby support and resistance, then proposes one order. Python checks the idea. [Factor](https://github.com/Fawkes93/factor) places anything that passes on cTrader with the label `POC`.

## How it decides

Each check builds a short picture of gold and asks a model what to do with one book.

1. Read up to 120 days of XAU/USD 15-minute bars from `poc.sqlite`. Each check asks cTrader only for the slices that file does not have, 21 days at a time, newest first. After a restart the saved bars remain, and the request is the gap since the last bar. A rate limit keeps what is already stored. The same bars supply the value area, support, resistance, and trend. If cTrader returns nothing and the file is empty, the map falls back to Reaktor candles.
2. Take the live cTrader bid and ask. Factor keeps that stream open, so a check reads the latest quote instead of opening a new session. The price on the map is the mid. A buy is checked and sent on the ask. A sell is checked and sent on the bid. If the quote is down, use Twelve Data, then the close of the last candle.
3. Build two volume profiles from those bars: the last completed week, and the week still forming. Weeks start on Monday at 00:00 in Europe/Bucharest. Point of control (POC) is the price where the most ticks printed. The value area is the band around it that holds about 70% of that weight. VAH is the top of the band. VAL is the bottom.
4. Send that map, the bid, the ask, the open position, any working pending order, and the recent closed trades to the model. The model answers with one JSON decision: leave the book, place a market order, or place a pending order. It also returns a stop, a target, a confidence score, and up to four prices that should wake an earlier check.

When `DEEPSEEK_API_KEY` is set, the first model is `deepseek-flash`, with two tries. A rate limit skips the remaining try. A timeout or HTTP 503 waits 20 seconds and uses the second try. If DeepSeek fails, or the key is missing, `gemini-4-hydrogen` takes the check with the same two tries. If Hydrogen fails, Grok 4.7 takes the check once. If every model that was asked fails, the check stores the error and sends no order.

The book holds one active trade. A new order is blocked while a position is open or a pending order is still working. After that trade is gone, the next check can enter again. On the weekend the check does not ask the model and does not send an order. The open trade is left with its stop.

## How an order is placed

The model never talks to the broker. Python accepts or rejects the idea, then Factor sends the order.

1. If the model asks to cancel the working pending order, that cancel goes to Factor first. A replacement is allowed in the same check only after the cancel is confirmed.
2. If a position is open, the model may leave it, close it, or move the stop to the entry price. A stop is not widened.
3. A new idea is rejected when the book is halted, confidence is below 60, the value area is missing, the position list could not be loaded, another trade is already working, today's realized losses have reached `MAX_DAILY_LOSS_USD`, or the stop would lose more dollars than the cash balance.
4. A market order is allowed only while gold is open. A pending order is allowed during the weekday 21:00–22:00 UTC break, and is blocked from Friday 21:00 UTC through Sunday 22:00 UTC. Gold is also closed for that same hour on other weekdays.
5. The stop and target must sit on the correct side of the entry. The stop must be at least $5 away. At 0.01 lot, one dollar of gold price is about one dollar of profit or loss, and the stop may not risk more than $25. A larger size keeps that same price distance, so 0.02 lot may lose $50. When the cash balance is known, the stop also has to fit inside that balance: a $20 stop is refused on a $19 account. Under $100 the size stays 0.01 lot, so a stop that fits can still be a large share of a small account. Reward must be at least `MIN_RR` times the risk. The default is 1.0, so the target may equal the stop distance, and a higher `MIN_RR` still applies. `MIN_RR` cannot be set below 1.0.
6. Python chooses the order type. A market order is for a level price is already at. A buy limit rests below the price and a buy stop rests above it. A sell limit rests above the price and a sell stop rests below it. Size is 0.01 lot for each whole $100 of account balance: under 100 stays 0.01, 100 to 199 is 0.01, and 200 to 299 is 0.02. The balance is the cash balance on the Factor positions response, not equity. `VOLUME_LOTS` is used only when that balance is absent, which is stub mode. HTTP mode refuses the order when the balance is missing. The model's own size is ignored.
7. The accepted order is `POST /api/ai/orders` on Factor: account, `XAUUSD`, side, volume, order type, entry, stop, target, and the label `POC`. A market buy is priced on the ask and a market sell on the bid. Factor places it on the cTrader account in `FACTOR_ACCOUNT_ID`.
8. A market fill is stored as an open trade. A limit or stop is stored as the one working pending order. Telegram names the cTrader order id. When that position later disappears, the dollar result is the change in account cash if exactly one USD position closed and the previous cash balance is known. Otherwise the result stays an estimate from the quote at that check.

`FACTOR_MODE=stub` keeps the same checks and stores the order in memory. Nothing is sent to Factor or cTrader.

## Dependencies

Services:

| Service | Required | What it is used for |
| --- | --- | --- |
| Python 3.11 or newer | Yes | Runs the process |
| DeepSeek API | No | The first decision, from `deepseek-flash`, when `DEEPSEEK_API_KEY` is set |
| Gemini API | Yes | The decision when DeepSeek is missing or fails, from `gemini-4-hydrogen` |
| Factor | To send orders and read the market | cTrader orders, open positions, 15-minute bars, and the live bid/ask |
| cTrader account | To send orders and read the market | The account id Factor should trade |
| Reaktor candles | Fallback | Used only when the cTrader bars do not load |
| Twelve Data | No | Live price when the cTrader quote does not load. The last candle close is the next fallback |
| xAI | No | Grok 4.7 when DeepSeek and Hydrogen fail |
| Telegram | No | Order notes, errors, a 12-hour note, and commands |

Python packages in `requirements.txt`:

| Package | What it is used for |
| --- | --- |
| `httpx` | Calls to DeepSeek, Gemini, xAI, Twelve Data, Reaktor, Factor, and Telegram |
| `pydantic` | Parses the model decision |
| `apscheduler` | Hourly check |
| `python-telegram-bot` | Command bot |
| `python-dotenv` | Loads `.env` |
| `pytest` | Tests |

## Install locally

```bash
git clone https://github.com/Fawkes93/poc.git
cd poc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

On Windows the virtualenv activates with `.venv\Scripts\activate`.

Fill `.env` before the first run. Startup refuses to start without `GEMINI_API_KEY`. Stub mode also requires the Reaktor URL and key, because that mode has no cTrader bars. HTTP mode reads cTrader bars and starts without Reaktor.

| Variable | Purpose |
| --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek key. When set, `deepseek-flash` is asked first |
| `DEEPSEEK_MODEL` | DeepSeek model. Default `deepseek-flash` |
| `GEMINI_API_KEY` | Gemini key |
| `GEMINI_MODEL` | Gemini model. Default `gemini-4-hydrogen` |
| `XAI_API_KEY` | Grok key. `GROK_API_KEY` is accepted under the same name |
| `GROK_MODEL` | Default `grok-4.7` |
| `TWELVEDATA_API_KEY` | Fallback live price. Optional when Factor can quote |
| `REAKTOR_SUPABASE_URL` | Fallback 15-minute bars when cTrader returns nothing. Required at startup only when `FACTOR_MODE` is not `http` |
| `REAKTOR_SUPABASE_KEY` | Key that can read `public.candles` |
| `FACTOR_BASE_URL` | Factor origin, with no path |
| `FACTOR_API_TOKEN` | Bearer token for the Factor AI routes |
| `FACTOR_ACCOUNT_ID` | cTrader account id |
| `FACTOR_MODE` | `http` sends orders to Factor. `stub` keeps them in memory. If the variable is omitted, the process uses `stub`. The sample file sets `http` |
| `AI_LABEL` | Broker label. Default `POC` |
| `TELEGRAM_BOT_TOKEN` | Bot token. Optional |
| `TELEGRAM_CHAT_ID` | Owner chat, if `/start` has not linked one yet |
| `VOLUME_LOTS` | Size when the account balance is absent. Default `0.01`. Stub mode uses this. HTTP mode uses 0.01 lot per $100 of balance instead |
| `MAX_LOSS_USD` | Most one order may lose at that size. Default `25` |
| `MAX_DAILY_LOSS_USD` | New entries stop once today's realized losses reach this amount. Default `25`. Wins do not reduce it |
| `MIN_STOP_USD` | Closest allowed stop. Default `5` |
| `MIN_RR` | Minimum reward divided by risk. Default `1.0`. Values below 1.0 are raised to 1.0 |
| `MIN_CONFIDENCE` | Minimum model score, from 0 to 100. Default `60` |
| `HISTORY_DAYS` | Days of 15-minute bars kept in `poc.sqlite`. Default `120`. cTrader is asked only for the missing slices |
| `LOG_HTTP` | `true` serves the log page. `false` leaves it off |
| `LOG_HTTP_HOST` | Bind address. Default `127.0.0.1` |
| `LOG_HTTP_PORT` | Default `8787` |

```bash
python -m poc --once
python -m poc
python -m poc --symbol XAUUSD --symbol EURUSD
python -m poc --symbol XAUUSD --symbol EURUSD
pytest -q
```

`python -m poc --once` runs a single check and exits. `python -m poc` stays up on XAUUSD: a check at minute 5 of every UTC hour, including when that minute starts late, a price poll every 60 seconds, a log page, and Telegram commands when a bot token is set. When the live price crosses a level the model left, that poll runs one extra check. Another alert check then waits 10 minutes. `.env` and `poc.sqlite` stay on the machine. Neither file is part of the repository.

`python -m poc --symbol XAUUSD --symbol EURUSD` is one process with two books. It polls Telegram once, so a second copy of the bot is not competing for the same bot token. Gold stays in `poc.sqlite`. EURUSD stays in `poc-eurusd.sqlite`. The log page is the gold port, 8787, and each row is marked with its pair. `/status` shows both. `/halt` stops new entries on every pair, and `/halt EURUSD` stops one. `/flat` needs the pair when more than one is running. A pair that is running can send an order. Both books use the label `POC`, because that is the label Factor accepts, and each book only manages positions in its own symbol. They share the cTrader account and its cash. The daily loss cap is counted separately in each file. Stop the process that is already running before starting this one. Two processes with this bot token both try to read commands, and Telegram answers neither reliably. A euro-only process listens too, and its log page is port 8788 so it does not take the gold page. GBPUSD and the other pairs quoted in USD can be added the same way. Two processes on the same pair can each send an order.

## Logs

`python -m poc` serves the log at http://127.0.0.1:8787/. Each pair has its own candlestick chart, drawn with TradingView's free Lightweight Charts library, and its own log under that chart. The chart shows the last week of 15-minute bars and only the next decision: the prior value area, alert prices that wake a check, and the working order's entry, stop, and target. Swing zones and the developing week profile stay off the chart. Times are shown as `21 Nov 18:05` UTC. The page refreshes every 5 seconds and can be limited to today, yesterday, or last week, and to Info, Warning, or Error. Last week is the previous Monday through Sunday. Rows older than that week are deleted. Warning is the `warn` level in SQLite. Error also includes rows from the errors table. The page binds to localhost. Set `LOG_HTTP=false` to leave it off.

## Messages

`/start` links the owner chat. `/subscribe` adds another chat. `/unsubscribe` removes it. Subscribed chats receive the same notes and cannot place or flatten trades. `/status`, `/check`, `/halt`, `/resume`, and `/flat` stay on the owner chat. `/check` runs a cycle now. With more than one pair, `/check` runs each book and `/check EURUSD` runs one. A halted pair is skipped by `/check`, by the hourly cycle, and by price alerts. `/halt` leaves an open position in place. `/resume` puts that pair back into the next cycle. `/flat` closes POC positions and cancels the working pending order.

Notes, orders, and errors are stored in `poc.sqlite` beside the process. Errors, and a short note every 12 hours, go to the linked chats.

## Risk

The process can place, cancel, and close broker orders on the configured cTrader account. The checks above reject some ideas. A new entry is refused once today's realized losses reach `MAX_DAILY_LOSS_USD`. That sum uses the cash change when the close recorded one. A pending order that fills and is already closed before a check sees the position is not included in that sum. A stop that would lose more than the cash balance is also refused. Use a demo account until the path is trusted. Run one process per pair. Two processes on the same pair can each send an order.
