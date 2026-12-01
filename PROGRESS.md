# POC progress

Running notes for the XAUUSD book. The next review is planned for about two to four weeks after the latest entry. Read this file before measuring again. `poc.sqlite` is the live book and is not in git. Do not edit `.env`. Do not restart the process unless asked. Do not commit unless asked. Tests are `.venv/bin/pytest` from this repo.

## How to review next time

1. Read the latest entry below, then `topics/poc-reviews.md` in the workspace memory if that file is still there.
2. Confirm whether the process was restarted after 2026-12-01. The close-figure change and the cash-fit check are in the working tree and are loaded only on the next `python -m poc`.
3. From `poc.sqlite`, list `kind='close'` with `detail` (`pnl_usd`, `pnl_source`, `quote_pnl`, `exit_price`, stop, target). List `state.cash_balance`, `state.pending`, and `state.open_ids`.
4. Walk `logs` where `event='cycle'` and keep each change in `balance`. A single close should move cash by the same amount as `pnl_usd` when `pnl_source` is `balance`.
5. Count system comments by day: `none`, `daily_loss`, `placed_pending`, `placed_market`, `model_fail`, `weekend`. Count `logs.event='model_fallback'` and `errors`.
6. Compare cash now with $19.29 at 2026-12-01 18:58 UTC. If the slide continued, decide the floor that was left open below.
7. Closes with no `pnl_source` after 2026-12-01 were written by the process that was already running. If exactly one close lines up with one cash step, correct that row the same way as the 2026-12-01 backfill. Leave the quote number in `quote_pnl`.

## 2026-12-01

Two cTrader logins. The app on this laptop is demo login `10093658` (Factor account 48137878). The running POC process sends to live login `6168349` (Factor account 48027566). The first live POC order is 2026-11-24 15:08 UTC. Everything before that in `poc.sqlite` was the demo. The cash drop below is only the live login.

The demo terminal did make money over these weeks. That result is mostly the other Factor strategies on the same login, `dawn_cross` and `asia_breakout_h`, not the value-area book. Their broker nets from 2 Nov through 1 Dec sum to about +$207. The 1 Dec journal closes are those: buy 3614.76 closed 3638.08 for +$21.80, and buy 3625.29 closed 3665.06 for +$39.78. A statement exported 16 Nov (`cT_10093658_2026-11-16_09-41.csv`) shows that login near $281. The deals cache under `~/cTrader` is encrypted, so the journal, that statement, and Factor's stored outcomes are the broker record.

POC on the demo, 11–24 Nov, has a broker net on only four closes, and those four sum to +$24.36: +19.66, −9.78, +21.58, −7.10. The journal has two more that Factor stored as unknown. Sell 3993.26 closed 3974.56 (about +$18.70, the target) on 12 Nov, and POC never wrote a close because the fill was gone before the next check. Sell 3891.67 closed 3898.09 (about −$6.42, the stop). The statement's sell 3871.61 closed 3878.58 for −$7.21 matches the 16 Nov POC order whose local log says +$20.46. Most other demo POC closes still have no broker net. Factor marked those orders closed within seconds of placement, before a deal existed.

A separate book, label `AI-GOLD-v1` on the EUR login `6182302`, has stored realized pnl of +$112.49 from 26 Oct to 1 Dec. By week that was +28, +63, +75, +199, then −204 and −48. The weekly review notes in Factor describe that book. It is not the POC process.

Live HTTP book, trading on, label `POC`, model `gemini-4-hydrogen`, then Grok 4.7. Last commit on `main` is `69f1653` (2026-11-21). Origin matches that commit. The process in this review had been up since Sunday 29 Nov about 08:00 local (pid 62954) and was still the code from before this entry.

### Cash

Account cash, from Factor's positions balance, not equity:

| UTC | Cash | What changed it |
| --- | --- | --- |
| 2026-11-24 15:39 | 102.48 | First stored balance. After the morning's closed trades. |
| 2026-11-25 12:21 | 94.70 | Sell stop, −7.78 |
| 2026-11-25 19:04 | 83.13 | Sell stop, −11.57 |
| 2026-11-27 05:25 | 65.84 | Sell stop, −17.29 |
| 2026-11-30 14:10 | 46.75 | Buy stop, −19.09 |
| 2026-11-30 15:05 | 31.33 | Sell stop, −15.42 |
| 2026-12-01 01:04 | 19.58 | Sell stop, −11.75 |
| 2026-12-01 15:05 | 19.29 | Buy scratch, −0.29 |

Those seven steps sum to −83.19 and land on 19.29. Nothing else moved the cash on the live login in that window, so the drop is the live POC book after 24 Nov 15:08. It is not the demo history in the cTrader app. Six closes were stop-outs. The last was a scratch after a move to breakeven (−0.29). No winner in the cash window. Size on every fill was 0.01 lot. At the last check the map was weekly trend down, daily trend up, price under the developing week's value area.

The working order at the review was sell limit `96305945` at 3618.72, stop 3628, target 3587.2, placed 2026-12-01 15:51 UTC. About $9.28 of risk on $19.29 of cash. It was left working.

### What the stored results were doing

Through 2026-11-24 13:38 the close figure is still the quote when the position left the open list. Those 14 rows sum to about +47.95, with 7 winners. Three of the losses printed far through the stop (13 Nov −19.22 vs a $6.39 stop, 17 Nov −14.27 vs an $8 stop, 23 Nov −34.34 vs a $7 stop). There is no cash series before 24 Nov 15:39, so that +47.95 is not a broker result. Stops do work once cash is available: each of the six later stop-outs moved cash by about the stop distance, including commission.

The quote also missed the other way. On 30 Nov 15:05 the quote said −9.80 while cash moved −15.42, which is the stop. The daily-loss gate uses the stored figure. The 27 Nov quote of −27.99 blocked the rest of that UTC day (40 `daily_loss` comments). Cash that day was −17.29, under the $25 gate. The same thing happened late on 25 Nov (quote day about −28, cash about −19).

The database sum of all 21 closes is now −35.24: quote figures through 24 Nov, cash figures after. `state.cash_balance` was set to `19.29` so the next single close can use the cash step. Closes before 25 Nov were left as quotes.

### Book behavior besides the result

- First fill 2026-11-13, 21 closes by 2026-12-01. About 608 model answers. Most checks are `none` or the weekend idle path.
- Selling dominated while weekly and daily trends were down and gold fell from about 3900 toward 3500. From 29 Nov the model also bought. The cash losses are the bounce, with the daily trend up and the weekly trend still down.
- One working order is holding. The 12 Nov burst of `order not found` on one id did not repeat. Later cancels are the model replacing a limit.
- `move_sl_to_breakeven` has been used. The 1 Dec scratch matches that path.
- Model fallback warnings are concentrated on 23–26 Nov (112), while `gemini-3.6-flash` was still in the chain. From 27 Nov the check log has no model-failure comments. The working tree calls Hydrogen twice, then Grok once. A 429 skips the second Hydrogen try.
- Eight errors, all network: timeouts, connection reset, and a DNS failure at 2026-11-30 07:05 UTC. The following checks ran.
- 57 quote warnings, all `could not load quote: spot is stale`. The check then uses Twelve Data, then the last bar.
- Bars in `poc.sqlite`: 7878, from 2026-08-03 through 2026-12-01 18:30.
- Lot size follows cash in steps of 0.01 per $100, and under $100 stays 0.01. That rule is why a $19 account still sends 0.01. Balance has been logged on cycle rows since 2026-11-24 15:39 (102.48 down to 19.29). The log page is dark by default, with `?theme=light`.

### Changes in this review

Loaded on the next process start:

- One USD close stores the cash change as `pnl_usd`, keeps the quote figure as `quote_pnl`, and sets `pnl_source` to `balance`. The daily-loss sum and the model's recent trades use that cash figure. Two closes on the same check, a missing prior balance, or a non-USD balance still store the quote.
- A new order is rejected with `balance_risk` when the stop's dollars are larger than the cash balance. The $25 cap and the 1.2 reward multiple are unchanged. Under $100 the size stays 0.01, so a stop that fits in $19 can still be most of the account. The resting sell at 3618.72 fits ($9.28 < $19.29) and was not cancelled.
- The seven cash rows above were corrected in `poc.sqlite`. The quote number is in `quote_pnl` on those rows.
- 66 tests passed.

Left as they are, on purpose:

- No new trend filter. Weekly down plus daily up is still allowed to sell. That is the open question if the next window keeps losing on sells.
- No halt under a dollar floor. The earlier rule still trades 0.01 under $100. A floor, or refusing 0.01 once the cash is below $50, is the decision to make if cash is still near or below $20 next time.
- Reward multiple stays 1.2. Wins still do not reduce the daily loss.
- No Factor change. The positions payload already carries the cash balance, and the seven steps matched it exactly.
- The running process was not restarted and nothing was committed.

### Open at the next review

- Live login `6168349` cash versus $19.29, and whether `96305945` filled, was cancelled, or is still working. Demo login `10093658` is the cTrader app on this laptop. Keep its `dawn_cross` and `asia_breakout` results out of the POC sum.
- Whether new closes have `pnl_source=balance` and match the cash steps.
- Whether `balance_risk` refused anything, and whether 0.01 on this cash is still acceptable.
- Sell results while the daily trend stays up.
- Whether the Hydrogen path is still free of the 23–26 Nov fallback pile.
- The working tree is still uncommitted on top of `69f1653`: balance-based size, Hydrogen as the only Gemini model, the dark log page, and this review's close figure.
