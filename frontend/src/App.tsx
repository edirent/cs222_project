import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  BrainCircuit,
  Database,
  FileText,
  Gauge,
  RefreshCw,
  ShieldCheck,
  Target,
  Timer,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import "./App.css";

const api = axios.create({
  baseURL: import.meta.env.DEV ? "" : "http://127.0.0.1:8000",
});

type EngineKind = "helix" | "polymarket";
type HelixMode = "taker" | "maker" | "no_actions";
type PolyInterval = "1d" | "1w" | "1m" | "max";

interface DatasetInfo {
  path: string;
  name: string;
  sizeBytes: number;
}

interface HelixAlphaPayload {
  code: string;
  engine: {
    root: string;
    binary: string;
    binaryExists: boolean;
  };
  datasets: {
    replays: DatasetInfo[];
    trades: DatasetInfo[];
  };
  defaults: {
    mode: HelixMode;
    replay: string;
    trades: string;
    initialCapital: number;
    notional: number;
    intervalMs: number;
    maxActions: number;
    makerTtlMs: number;
    advHorizonMs: number;
  };
}

interface PolymarketAlphaPayload {
  code: string;
  defaults: {
    marketSlug: string;
    outcome: string;
    interval: PolyInterval;
    fidelity: number;
    initialCapital: number;
    tradeNotional: number;
    maxPositionNotional: number;
    entryBelow: number;
    exitAbove: number;
    maWindow: number;
    maEdgeBps: number;
    slippageBps: number;
  };
}

interface PolymarketOutcome {
  name: string;
  tokenId: string;
  price: number;
}

interface PolymarketMarket {
  marketSlug: string;
  question: string;
  active: boolean;
  closed: boolean;
  acceptingOrders: boolean;
  endDate: string | null;
  outcomes: PolymarketOutcome[];
  bestBid: number;
  bestAsk: number;
  lastTradePrice: number;
  liquidity: number;
  volume: number;
}

interface BacktestMetrics {
  pnlTotal: number;
  pnlPercent: number;
  maxDrawdown: number;
  maxDrawdownPercent: number;
  fitness: number;
  initialCapital: number;
  fees: number;
  gross: number;
  realized: number;
  unrealized: number;
  turnover: number;
  fillRate: number;
  makerFillRate: number;
  fillsTotal: number;
  makers: number;
  takers: number;
  rejectsTotal: number;
  identityOk: boolean;
  sharpe1s: number;
  sharpe10s: number;
}

interface ChartDataPoint {
  date: string;
  equity: number;
}

interface BacktestRun {
  engine: EngineKind;
  runId: string;
  mode: string;
  replay?: string;
  trades?: string | null;
  marketSlug?: string;
  outcome?: string;
  metricsPath: string;
  fillsPath?: string;
  tradesPath?: string;
  equityPath?: string;
  durationMs: number;
  command: string;
  stderrTail?: string;
}

interface BacktestResponse {
  metrics: BacktestMetrics;
  chartData: ChartDataPoint[];
  run: BacktestRun;
}

function formatDollars(value: number) {
  return value.toLocaleString(undefined, {
    maximumFractionDigits: 2,
    minimumFractionDigits: 2,
  });
}

function formatCompact(value: number) {
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function fileLabel(row: DatasetInfo) {
  return `${row.name} (${(row.sizeBytes / 1024).toFixed(1)} KB)`;
}

function App() {
  const [activeEngine, setActiveEngine] = useState<EngineKind>("helix");

  const [helixCode, setHelixCode] = useState("Loading Helix command...");
  const [polyCode, setPolyCode] = useState("Loading Polymarket strategy...");
  const [engineReady, setEngineReady] = useState(false);
  const [replays, setReplays] = useState<DatasetInfo[]>([]);
  const [tradeFiles, setTradeFiles] = useState<DatasetInfo[]>([]);
  const [metrics, setMetrics] = useState<BacktestMetrics | null>(null);
  const [chartData, setChartData] = useState<ChartDataPoint[]>([]);
  const [run, setRun] = useState<BacktestRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMarket, setLoadingMarket] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [helixMode, setHelixMode] = useState<HelixMode>("taker");
  const [replay, setReplay] = useState("data/replay/btc_l2_mini.csv");
  const [trades, setTrades] = useState("data/replay/btc_trades_mini.csv");
  const [initialCapital, setInitialCapital] = useState(10000);
  const [notional, setNotional] = useState(200);
  const [intervalMs, setIntervalMs] = useState(5);
  const [maxActions, setMaxActions] = useState(4000);
  const [makerTtlMs, setMakerTtlMs] = useState(2000);
  const [advHorizonMs, setAdvHorizonMs] = useState(100);
  const [advFatalMissing, setAdvFatalMissing] = useState(false);

  const [marketSlug, setMarketSlug] = useState("will-anthropic-or-openai-ipo-first");
  const [outcome, setOutcome] = useState("Anthropic");
  const [polyInterval, setPolyInterval] = useState<PolyInterval>("1m");
  const [fidelity, setFidelity] = useState(60);
  const [tradeNotional, setTradeNotional] = useState(250);
  const [maxPositionNotional, setMaxPositionNotional] = useState(1000);
  const [entryBelow, setEntryBelow] = useState(0.66);
  const [exitAbove, setExitAbove] = useState(0.67);
  const [maWindow, setMaWindow] = useState(12);
  const [maEdgeBps, setMaEdgeBps] = useState(25);
  const [slippageBps, setSlippageBps] = useState(20);
  const [polyMarket, setPolyMarket] = useState<PolymarketMarket | null>(null);

  const loadPolymarketMarket = useCallback((slug: string, preferredOutcome?: string) => {
    if (!slug.trim()) {
      return;
    }
    setLoadingMarket(true);
    setError(null);
    api
      .get<PolymarketMarket>(`/api/polymarket/market/${encodeURIComponent(slug.trim())}`)
      .then((res) => {
        setPolyMarket(res.data);
        const names = res.data.outcomes.map((row) => row.name);
        if (preferredOutcome && names.includes(preferredOutcome)) {
          setOutcome(preferredOutcome);
        } else if (names.length > 0) {
          setOutcome(names[0]);
        }
      })
      .catch((err: unknown) => {
        const msg = axios.isAxiosError(err) ? err.message : "Could not load Polymarket market";
        setError(msg);
      })
      .finally(() => setLoadingMarket(false));
  }, []);

  useEffect(() => {
    api
      .get<HelixAlphaPayload>("/api/alpha")
      .then((res) => {
        setHelixCode(res.data.code);
        setEngineReady(res.data.engine.binaryExists);
        setReplays(res.data.datasets.replays ?? []);
        setTradeFiles(res.data.datasets.trades ?? []);
        setHelixMode(res.data.defaults.mode);
        setReplay(res.data.defaults.replay);
        setTrades(res.data.defaults.trades);
        setInitialCapital(res.data.defaults.initialCapital);
        setNotional(res.data.defaults.notional);
        setIntervalMs(res.data.defaults.intervalMs);
        setMaxActions(res.data.defaults.maxActions);
        setMakerTtlMs(res.data.defaults.makerTtlMs);
        setAdvHorizonMs(res.data.defaults.advHorizonMs);
      })
      .catch(() => {
        setHelixCode("// Could not load Helix API metadata. Start FastAPI on port 8000.");
      });
  }, []);

  useEffect(() => {
    api
      .get<PolymarketAlphaPayload>("/api/polymarket/alpha")
      .then((res) => {
        setPolyCode(res.data.code);
        setMarketSlug(res.data.defaults.marketSlug);
        setOutcome(res.data.defaults.outcome);
        setPolyInterval(res.data.defaults.interval);
        setFidelity(res.data.defaults.fidelity);
        setTradeNotional(res.data.defaults.tradeNotional);
        setMaxPositionNotional(res.data.defaults.maxPositionNotional);
        setEntryBelow(res.data.defaults.entryBelow);
        setExitAbove(res.data.defaults.exitAbove);
        setMaWindow(res.data.defaults.maWindow);
        setMaEdgeBps(res.data.defaults.maEdgeBps);
        setSlippageBps(res.data.defaults.slippageBps);
        loadPolymarketMarket(res.data.defaults.marketSlug, res.data.defaults.outcome);
      })
      .catch(() => {
        setPolyCode("// Could not load Polymarket API metadata. Start FastAPI on port 8000.");
      });
  }, [loadPolymarketMarket]);

  const helixPayload = useMemo(
    () => ({
      mode: helixMode,
      replay,
      trades: helixMode === "no_actions" ? null : trades || null,
      initialCapital,
      notional,
      intervalMs,
      maxActions,
      makerTtlMs,
      advHorizonMs,
      advFatalMissing,
    }),
    [
      helixMode,
      replay,
      trades,
      initialCapital,
      notional,
      intervalMs,
      maxActions,
      makerTtlMs,
      advHorizonMs,
      advFatalMissing,
    ],
  );

  const polyPayload = useMemo(
    () => ({
      marketSlug,
      outcome,
      interval: polyInterval,
      fidelity,
      initialCapital,
      tradeNotional,
      maxPositionNotional,
      entryBelow,
      exitAbove,
      maWindow,
      maEdgeBps,
      slippageBps,
    }),
    [
      marketSlug,
      outcome,
      polyInterval,
      fidelity,
      initialCapital,
      tradeNotional,
      maxPositionNotional,
      entryBelow,
      exitAbove,
      maWindow,
      maEdgeBps,
      slippageBps,
    ],
  );

  const handleRunBacktest = useCallback(() => {
    setLoading(true);
    setError(null);
    const endpoint = activeEngine === "helix" ? "/api/backtest" : "/api/polymarket/backtest";
    const payload = activeEngine === "helix" ? helixPayload : polyPayload;
    api
      .post<BacktestResponse>(endpoint, payload)
      .then((res) => {
        setMetrics(res.data.metrics);
        setChartData(res.data.chartData);
        setRun(res.data.run);
        if (activeEngine === "helix") {
          setEngineReady(true);
        }
      })
      .catch((err: unknown) => {
        if (axios.isAxiosError(err)) {
          const detail = err.response?.data?.detail;
          if (typeof detail === "string") {
            setError(detail);
          } else if (detail?.message) {
            setError(`${detail.message} ${detail.stderr ?? ""}`.trim());
          } else {
            setError(err.message);
          }
        } else {
          setError("Backtest request failed");
        }
      })
      .finally(() => setLoading(false));
  }, [activeEngine, helixPayload, polyPayload]);

  const handleViewReport = () => {
    const base = import.meta.env.DEV ? "" : "http://127.0.0.1:8000";
    const engine = run?.engine ?? activeEngine;
    const suffix = run ? `?run_id=${encodeURIComponent(run.runId)}` : "";
    const path = engine === "polymarket" ? "/api/polymarket/report" : "/api/report";
    window.open(`${base}${path}${suffix}`, "_blank", "noopener,noreferrer");
  };

  const displayedCode = run?.command ?? (activeEngine === "polymarket" ? polyCode : helixCode);
  const runButtonLabel = activeEngine === "polymarket" ? "Run Polymarket Backtest" : "Run Helix Backtest";

  return (
    <div className="trading-dashboard dark-mode">
      <header>
        <div>
          <h1>Prediction Market Backtest Console</h1>
          <p>Helix microstructure replay plus Polymarket naive strategy backtests</p>
        </div>
        <span className={engineReady || activeEngine === "polymarket" ? "status-pill ready" : "status-pill"}>
          <ShieldCheck size={16} />
          {activeEngine === "polymarket" ? "Polymarket CLOB" : engineReady ? "Engine Ready" : "Build On Run"}
        </span>
      </header>

      <main className="dashboard-grid">
        <section className="card engine-section">
          <h2>
            <Activity size={20} /> Backtest Source
          </h2>
          <div className="engine-tabs" role="group" aria-label="Backtest source">
            <button
              type="button"
              className={activeEngine === "helix" ? "tab active" : "tab"}
              onClick={() => setActiveEngine("helix")}
            >
              Helix Replay
            </button>
            <button
              type="button"
              className={activeEngine === "polymarket" ? "tab active poly-active" : "tab"}
              onClick={() => setActiveEngine("polymarket")}
            >
              Polymarket Naive
            </button>
          </div>
        </section>

        <section className="card alpha-section">
          <h2>
            <BrainCircuit size={20} />
            {activeEngine === "polymarket" ? "Naive Polymarket Strategy" : "Helix Execution Contract"}
          </h2>
          <pre className="code-block">{displayedCode}</pre>
        </section>

        {activeEngine === "helix" ? (
          <section className="card dataset-section">
            <h2>
              <Database size={20} /> Replay Inputs
            </h2>
            <div className="control-grid">
              <div className="control-group">
                <label htmlFor="replay">L2 replay CSV</label>
                <select id="replay" value={replay} onChange={(e) => setReplay(e.target.value)}>
                  {replays.map((row) => (
                    <option key={row.path} value={row.path}>
                      {fileLabel(row)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="control-group">
                <label htmlFor="trades">Trades CSV</label>
                <select id="trades" value={trades} onChange={(e) => setTrades(e.target.value)}>
                  <option value="">No trades file</option>
                  {tradeFiles.map((row) => (
                    <option key={row.path} value={row.path}>
                      {fileLabel(row)}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </section>
        ) : (
          <section className="card dataset-section">
            <h2>
              <Database size={20} /> Polymarket Inputs
            </h2>
            <div className="market-load-row">
              <div className="control-group">
                <label htmlFor="market-slug">Market slug</label>
                <input
                  id="market-slug"
                  value={marketSlug}
                  onChange={(e) => setMarketSlug(e.target.value)}
                />
              </div>
              <button
                type="button"
                className="secondary-btn"
                onClick={() => loadPolymarketMarket(marketSlug, outcome)}
                disabled={loadingMarket}
              >
                <RefreshCw size={16} />
                {loadingMarket ? "Loading" : "Load"}
              </button>
            </div>
            <div className="control-grid">
              <div className="control-group">
                <label htmlFor="outcome">Outcome</label>
                <select id="outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
                  {polyMarket?.outcomes.map((row) => (
                    <option key={row.tokenId || row.name} value={row.name}>
                      {row.name} {row.price ? `(${row.price.toFixed(3)})` : ""}
                    </option>
                  )) ?? <option value={outcome}>{outcome}</option>}
                </select>
              </div>
              <div className="control-group">
                <label htmlFor="poly-interval">History interval</label>
                <select
                  id="poly-interval"
                  value={polyInterval}
                  onChange={(e) => setPolyInterval(e.target.value as PolyInterval)}
                >
                  <option value="1d">1 day</option>
                  <option value="1w">1 week</option>
                  <option value="1m">1 month</option>
                  <option value="max">Max</option>
                </select>
              </div>
              <div className="control-group">
                <label htmlFor="fidelity">Fidelity (minutes)</label>
                <input
                  id="fidelity"
                  type="number"
                  min={1}
                  max={1440}
                  value={fidelity}
                  onChange={(e) => setFidelity(Number(e.target.value))}
                />
              </div>
            </div>
            {polyMarket && (
              <div className="market-summary">
                <strong>{polyMarket.question}</strong>
                <div className="tiny-stats">
                  <span>{polyMarket.acceptingOrders ? "accepting orders" : "orders paused"}</span>
                  <span>bid {polyMarket.bestBid || "-"}</span>
                  <span>ask {polyMarket.bestAsk || "-"}</span>
                  <span>liquidity ${formatCompact(polyMarket.liquidity)}</span>
                </div>
              </div>
            )}
          </section>
        )}

        <section className="card backtest-controls">
          <h2>
            <Target size={20} /> Backtest Configuration
          </h2>

          {activeEngine === "helix" ? (
            <>
              <div className="mode-tabs" role="group" aria-label="Helix mode">
                <button
                  type="button"
                  className={helixMode === "taker" ? "tab active" : "tab"}
                  onClick={() => setHelixMode("taker")}
                >
                  Taker
                </button>
                <button
                  type="button"
                  className={helixMode === "maker" ? "tab active" : "tab"}
                  onClick={() => setHelixMode("maker")}
                >
                  Maker
                </button>
                <button
                  type="button"
                  className={helixMode === "no_actions" ? "tab active" : "tab"}
                  onClick={() => setHelixMode("no_actions")}
                >
                  No Actions
                </button>
              </div>

              <div className="control-grid">
                <div className="control-group">
                  <label htmlFor="capital">Initial capital ($)</label>
                  <input
                    id="capital"
                    type="number"
                    min={100}
                    step={100}
                    value={initialCapital}
                    onChange={(e) => setInitialCapital(Number(e.target.value))}
                  />
                </div>
                <div className="control-group">
                  <label htmlFor="notional">Order notional ($)</label>
                  <input
                    id="notional"
                    type="number"
                    min={5}
                    step={5}
                    value={notional}
                    disabled={helixMode === "no_actions"}
                    onChange={(e) => setNotional(Number(e.target.value))}
                  />
                </div>
                <div className="control-group">
                  <label htmlFor="interval">Interval (ms)</label>
                  <input
                    id="interval"
                    type="number"
                    min={1}
                    step={1}
                    value={intervalMs}
                    disabled={helixMode === "no_actions"}
                    onChange={(e) => setIntervalMs(Number(e.target.value))}
                  />
                </div>
                <div className="control-group">
                  <label htmlFor="max-actions">Max actions</label>
                  <input
                    id="max-actions"
                    type="number"
                    min={1}
                    step={10}
                    value={maxActions}
                    disabled={helixMode === "no_actions"}
                    onChange={(e) => setMaxActions(Number(e.target.value))}
                  />
                </div>
                {helixMode === "maker" && (
                  <>
                    <div className="control-group">
                      <label htmlFor="ttl">Maker TTL (ms)</label>
                      <input
                        id="ttl"
                        type="number"
                        min={1}
                        step={50}
                        value={makerTtlMs}
                        onChange={(e) => setMakerTtlMs(Number(e.target.value))}
                      />
                    </div>
                    <div className="control-group">
                      <label htmlFor="adv-horizon">Adv horizon (ms)</label>
                      <input
                        id="adv-horizon"
                        type="number"
                        min={1}
                        step={10}
                        value={advHorizonMs}
                        onChange={(e) => setAdvHorizonMs(Number(e.target.value))}
                      />
                    </div>
                  </>
                )}
              </div>

              {helixMode === "maker" && (
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={advFatalMissing}
                    onChange={(e) => setAdvFatalMissing(e.target.checked)}
                  />
                  Fail if adverse-selection horizon is missing
                </label>
              )}
            </>
          ) : (
            <div className="control-grid">
              <div className="control-group">
                <label htmlFor="poly-capital">Initial capital ($)</label>
                <input
                  id="poly-capital"
                  type="number"
                  min={100}
                  step={100}
                  value={initialCapital}
                  onChange={(e) => setInitialCapital(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="trade-notional">Trade notional ($)</label>
                <input
                  id="trade-notional"
                  type="number"
                  min={1}
                  step={10}
                  value={tradeNotional}
                  onChange={(e) => setTradeNotional(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="max-position">Max position notional ($)</label>
                <input
                  id="max-position"
                  type="number"
                  min={1}
                  step={10}
                  value={maxPositionNotional}
                  onChange={(e) => setMaxPositionNotional(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="entry-below">Entry below</label>
                <input
                  id="entry-below"
                  type="number"
                  min={0.01}
                  max={0.99}
                  step={0.01}
                  value={entryBelow}
                  onChange={(e) => setEntryBelow(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="exit-above">Exit above</label>
                <input
                  id="exit-above"
                  type="number"
                  min={0.01}
                  max={0.99}
                  step={0.01}
                  value={exitAbove}
                  onChange={(e) => setExitAbove(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="ma-window">MA window</label>
                <input
                  id="ma-window"
                  type="number"
                  min={2}
                  max={500}
                  value={maWindow}
                  onChange={(e) => setMaWindow(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="ma-edge">MA edge (bps)</label>
                <input
                  id="ma-edge"
                  type="number"
                  min={0}
                  max={5000}
                  value={maEdgeBps}
                  onChange={(e) => setMaEdgeBps(Number(e.target.value))}
                />
              </div>
              <div className="control-group">
                <label htmlFor="slippage">Slippage (bps)</label>
                <input
                  id="slippage"
                  type="number"
                  min={0}
                  max={1000}
                  value={slippageBps}
                  onChange={(e) => setSlippageBps(Number(e.target.value))}
                />
              </div>
            </div>
          )}

          {error && <p className="error-banner">{error}</p>}
          <div className="action-row">
            <button
              type="button"
              className="primary-btn"
              onClick={handleRunBacktest}
              disabled={loading || (activeEngine === "helix" ? !replay : !marketSlug || !outcome)}
            >
              <Activity size={16} />
              {loading ? "Running..." : runButtonLabel}
            </button>
            <button type="button" className="secondary-btn" onClick={handleViewReport}>
              <FileText size={16} /> View Report
            </button>
          </div>
        </section>

        {metrics && (
          <section className="metrics-summary">
            <div className="metric-card pnl">
              <h3>Total PnL</h3>
              <p className={metrics.pnlTotal >= 0 ? "positive" : "negative"}>
                ${formatDollars(metrics.pnlTotal)} ({metrics.pnlPercent}%)
                {metrics.pnlTotal >= 0 ? <TrendingUp size={24} /> : <TrendingDown size={24} />}
              </p>
            </div>
            <div className="metric-card drawdown">
              <h3>Max Drawdown</h3>
              <p className="negative">
                ${formatDollars(metrics.maxDrawdown)} ({metrics.maxDrawdownPercent}%)
              </p>
            </div>
            <div className="metric-card fitness">
              <h3>Sharpe</h3>
              <p>{metrics.sharpe10s.toFixed(2)}</p>
            </div>
            <div className="metric-card identity">
              <h3>Identity Gate</h3>
              <p className={metrics.identityOk ? "positive" : "negative"}>
                {metrics.identityOk ? "OK" : "Failed"}
              </p>
            </div>
            <div className="metric-card">
              <h3>{run?.engine === "polymarket" ? "Trades" : "Fills"}</h3>
              <p>
                {metrics.fillsTotal}
                <Gauge size={22} />
              </p>
            </div>
            <div className="metric-card">
              <h3>Fill Rate</h3>
              <p>{metrics.fillRate}%</p>
            </div>
            <div className="metric-card">
              <h3>Costs</h3>
              <p>${formatDollars(metrics.fees)}</p>
            </div>
            <div className="metric-card">
              <h3>Runtime</h3>
              <p>
                {run ? formatCompact(run.durationMs) : 0} ms
                <Timer size={22} />
              </p>
            </div>
          </section>
        )}

        {run && (
          <section className="card run-section">
            <h2>
              <ShieldCheck size={20} /> Run Artifacts
            </h2>
            <div className="artifact-grid">
              <div>
                <span>Engine</span>
                <code>{run.engine}</code>
              </div>
              <div>
                <span>Run ID</span>
                <code>{run.runId}</code>
              </div>
              <div>
                <span>Mode</span>
                <code>{run.mode}</code>
              </div>
              <div>
                <span>Metrics</span>
                <code>{run.metricsPath}</code>
              </div>
              {run.fillsPath && (
                <div>
                  <span>Fills</span>
                  <code>{run.fillsPath}</code>
                </div>
              )}
              {run.tradesPath && (
                <div>
                  <span>Trades</span>
                  <code>{run.tradesPath}</code>
                </div>
              )}
              {run.equityPath && (
                <div>
                  <span>Equity</span>
                  <code>{run.equityPath}</code>
                </div>
              )}
              {run.marketSlug && (
                <div>
                  <span>Market</span>
                  <code>{run.marketSlug} / {run.outcome}</code>
                </div>
              )}
            </div>
          </section>
        )}

        {chartData.length > 0 && (
          <section className="card chart-section">
            <h2>{run?.engine === "polymarket" ? "Polymarket Equity Curve" : "PnL Curve"}</h2>
            <ResponsiveContainer width="100%" height={320}>
              <AreaChart data={chartData} margin={{ top: 10, right: 30, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#333" />
                <XAxis dataKey="date" stroke="#aaa" minTickGap={24} />
                <YAxis stroke="#aaa" domain={["auto", "auto"]} />
                <Tooltip contentStyle={{ backgroundColor: "#181818", borderColor: "#3a3a3a" }} />
                <Area type="monotone" dataKey="equity" stroke="#10b981" fill="#10b98133" />
              </AreaChart>
            </ResponsiveContainer>
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
