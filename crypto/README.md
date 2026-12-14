# Pulse · Keyframe research engine

Use the [Pulse launcher](../README.md) for the combined application. The instructions below cover the standalone crypto tools. Run these commands from this directory.

# Keyframe

![Keyframe banner with a custom K mark and historical and projected candles](docs/banner.png)

Keyframe is a macOS crypto catalyst desk. It pairs X and Reddit reports with a ranked watchlist, CoinMarketCap profiles, and interactive Binance and GeckoTerminal charts.

## Install on macOS

From a checkout with Python 3.9 or newer and the Xcode Command Line Tools:

```sh
python3 news.py
app/install.sh
open -a Keyframe
```

Run `python3 news.py` to refresh the local feed. Reddit works through a public archive. The parent directory supplies Pulse by default. Set `KEYFRAME_PULSE_DIR` to override it. X collection uses Pulse's configured adapter, browser packages, and saved login. Set `KEYFRAME_PYTHON` for installation if Pulse uses a different Python environment. Credentials and generated data stay outside Git.

Type a ticker and press **Enter**. Keyframe checks Binance perpetuals and spot pairs, then searches GeckoTerminal for a matching pool. Use a network and token address for ambiguous or unlisted tickers, for example `eth:0xe0f63a424a4439cbe457d80e4f4b51ad25b2c56c`. Coverage depends on the exchange listing or tracked pool. DEX quotes show the selected pool and may start later than the token itself.

The range buttons set the starting viewport. Zoom out or pan left to see more history. When an hourly view reaches the edge of its recent candles, Keyframe requests older daily candles. Select **1W candles** for weekly aggregates and zoom out in that view to see the rest of the available history.

## Research scanner

A local research desk for directional crypto swings over one to fourteen days. The scanner ranks active Binance USDT altcoin perpetuals in both directions. Pulse inspired the discovery and ranking workflow. Meridian inspired the closed-candle replays, baselines and saved observations.

## Open the desk

Open `dashboard.html` or `output/index.html`. The dashboard is a self-contained snapshot that works offline. To refresh it on macOS or Linux, run these commands in this directory with Python 3.9 or newer. The data feed is public.

```sh
python3 swing.py scan
python3 swing.py examples
open output/index.html
```

`python3 swing.py watch` scans immediately and after each four-hour UTC close while the command runs. Use a local macOS LaunchAgent if you want the worker to run at login. The open dashboard reloads after each candle close. Each scan also saves its candle timestamp and actual observation time under `output/history/`.

## Read a setup

Each month the scanner takes the last Sunday CoinMarketCap snapshot before month start, then checks active Binance USDT perpetuals for the historical top 100. Select Top 50 for the narrower pool. BTC serves as the benchmark and stablecoins are excluded. Eligibility requires 19 consecutive closed four-hour candles, at least 5 million USDT of trailing 24-hour turnover, an aligned BTC return and usable price and volume history.

| Input | Maximum points |
| --- | ---: |
| Close near or through the prior 48-hour range edge | 30 |
| Directional 24-hour return relative to BTC | 25 |
| Directional 12-hour move relative to typical four-hour true range | 20 |
| Current quote volume relative to the preceding 18-bar median | 15 |
| Directional taker buying or selling over eight hours | 10 |

**Fresh** requires at least 65 points, a close in the outer quarter of the prior range or beyond it, and confirmation from BTC-relative strength and the 12-hour move. **Extended** marks qualifying setups that have already gained or lost at least 25% in one day or 40% in three days in the signal direction. **Watching** covers the remaining eligible names. The score measures agreement between these observations. Its predictive value is uncalibrated.

Use **Prior 50% week** or **Prior 80% week** to find contracts with a history of that size of move in the current signal direction. The scanner examines up to eight complete, non-overlapping seven-day blocks ending before the signal candle. It measures from each block's open to its most favorable high or low. Recently listed contracts can have fewer than eight complete weeks. This filter changes the displayed shortlist. The replay evaluates all fresh setups.

## Replay a window

```sh
python3 swing.py replay --symbols MUBARAKUSDT,WLFIUSDT --from 2026-10-01 --through 2026-10-31
python3 -m unittest -v
```

The date range selects signal times in UTC, inclusive of the final date. The symbol list defines the historical universe. The command publishes the latest comparison to the Replays tab and writes its observations and weekly controls to `output/replay.json`. Add `--out filename.json` to keep a separate copy.

Each signal sees only data through its candle close. Measurement starts at the next candle's open. Each symbol and direction gets at most one fresh alert per seven-day window from its last recorded alert. Opposing alerts remain visible. The baseline starts at the first eligible close and repeats every seven days at the next eligible close, in both directions. Eligibility uses the turnover and history available at that time. Incomplete observation windows are labeled and excluded from target counts.

**Best move** measures the most favorable price excursion from the reference open. **Adverse move** measures the largest excursion in the opposite direction. **At day seven** measures the directional change at the final close. These are unlevered contract-price observations. Trading costs, funding, liquidation, fills and stops would affect an actual position. Binance contract prices can differ from spot prices.

The two built-in case windows were selected after the selloffs were known. The October comparison uses a hand-selected basket of contracts and a single month. Neither sample establishes a general hit rate. A broader point-in-time universe including delisted contracts and forward observations would be needed to estimate one.

Market data comes from [Binance USD-M market data](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data). The scanner uses public read-only endpoints and runs locally.

## Return backtests

Open **Backtests** to compare entry rules, holds and baselines for either pool. Reproduce the frozen December 2, 2026 data cut from this directory.

```sh
python3 research_data.py
python3 swing.py backtest
```

The downloader caches monthly ranks, contract candles and actual funding settlements locally. The backtest also fetches any missing histories. It writes summary statistics to `output/performance.json` and individually auditable trades to `output/backtest-trades.csv.gz`. Research uses monthly market-cap membership from January 2022, including former constituents. A market must have a matching perpetual, sufficient historical liquidity and complete bars at the signal. Rank is checked again before a delayed entry.

| Entry | Modeled fill |
| --- | --- |
| Next open | Open immediately following a qualified four-hour signal |
| Continuation | Following four-hour bar must close further in the signal direction. Enter at the next open |
| Pullback | Wait up to three closed bars for a 1–4% move against the signal. Enter at the following open |

Holds are 1, 3, 7 and 14 days. Each instrument and side can have one pending or open position per rule. Opposite sides and different instruments may overlap. Every trade has equal initial notional. A same-side weekly baseline uses the same market, eligibility, costs and hold. Its entries are at least a week apart and occur after the previous position closes.

Training spans 2022–24. Per pool and side, the three highest average-net-return variants with at least 100 training trades and 30 validation trades advance. The best 2025 validation mean selects the rule before its 2026 performance is evaluated. Each split reserves its final 14 days and 12 hours for exits. The October 2026 and WLFI case windows had already been explored in the earlier scanner work. The reported 2026 comparison is chronological and retrospective.

The exit uses the open at the end of the holding period. Fees are 5 basis points per fill and adverse slippage is 3 basis points per fill. Positive funding debits longs and credits shorts using the historical settlement rate and mark price. When Binance omits the mark, the four-hour contract open at or preceding settlement estimates its notional. Funding is counted after entry through exit. Incomplete funding or internal candle gaps exclude the affected trade and appear in the JSON as unpriced. For a contract history that ends early, the last continuous close proxies the settlement; the CSV identifies these exits.

Returns are arithmetic averages of equal-notional trades. The simulator assumes sufficient collateral, with no leverage-based liquidation, compounding or portfolio capital limit. Prices at the four-hour boundary can move before a live scanner finishes. Funding and execution assumptions matter, particularly for the more volatile contracts.

Sources include [CoinMarketCap historical rankings](https://coinmarketcap.com/historical/), [Binance historical market files](https://github.com/binance/binance-public-data), and [Binance USD-M market data and funding history](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data).

The running scanner records the selected entry rules in `output/forward-entries.json`. Pending setups need a subsequent observed close to confirm. A gap in scans expires pending confirmations. Confirmed observations record their actual detection time and scheduled end date. These are forward alerts without broker orders or assumed live fills.

## Chart tools

Enter a crypto ticker or select the ranked watchlist. The chart uses hourly candles for 1D, 3D and 7D, and daily candles for 1M through 5Y. Long ranges use the exchange's actual history for the selected Binance spot pair or perpetual and show the first date available.

The gray seven-day model starts at the latest closed hourly price. It counts at most one bullish or bearish report per account over 48 hours and discounts each report with an 18-hour half-life. The signed score supplies a decaying drift scaled to recent daily volatility. Hollow and filled gray candles show the modeled open, high, low and close, and the shaded band scales with the square root of elapsed days. The band has no calibrated coverage probability. With zero directional reports the model uses neutral drift.

Use the chart toolbar to choose a drawing and click its anchors. Scroll or use plus and minus to zoom, select Pan to drag the viewport, and use Fit to restore the range. Sync shares drawings across ranges for the same contract and venue on this Mac. Turning Sync off gives the range its own drawing set. Select an anchor with Pointer and press Delete, or use Remove for the latest drawing. Shift-click Remove to clear the drawing set after confirmation. Export opens a native PNG save dialog.

## CoinMarketCap market data

Keyframe reads up to 1,000 listings, global market statistics and Fear & Greed from CoinMarketCap's public keyless API, cached for 15 minutes. If the API is unavailable before listings are cached, it can read the public listings pages. The Market tab displays the source and last successful collection time. Failed refreshes keep the previous data visible with a stale label.

Coin profiles use price and symbol matching to associate Binance marks with CoinMarketCap listings. It accounts for 1,000- and 1,000,000-token contracts and withholds ambiguous matches. Circulating percentage uses reported max supply where available, with total supply as the fallback. FDV and liquidity are separate metrics. Binance still supplies the chart candles and the instrument price used in the catalyst desk.

Right-drag the chart, or Control-drag on a Mac, to pan time and price together. Drag the bottom axis horizontally to scale time and drag the right axis vertically to scale price. Double-click an axis to reset it independently, or use **Fit** to reset both.
