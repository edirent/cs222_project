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

type BacktestMode = "taker" | "maker" | "no_actions";

interface DatasetInfo {
  path: string;
  name: string;
  sizeBytes: number;
}

interface AlphaPayload {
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
    mode: BacktestMode;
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

interface HelixRun {
  runId: string;
  mode: BacktestMode;
  replay: string;
  trades: string | null;
  metricsPath: string;
  fillsPath: string;
  durationMs: number;
  command: string;
  stderrTail: string;
}

interface BacktestResponse {
  metrics: BacktestMetrics;
  chartData: ChartDataPoint[];
  run: HelixRun;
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
  const [alphaCode, setAlphaCode] = useState("Loading Helix command...");
  const [engineReady, setEngineReady] = useState(false);
  const [replays, setReplays] = useState<DatasetInfo[]>([]);
  const [tradeFiles, setTradeFiles] = useState<DatasetInfo[]>([]);
  const [metrics, setMetrics] = useState<BacktestMetrics | null>(null);
  const [chartData, setChartData] = useState<ChartDataPoint[]>([]);
  const [run, setRun] = useState<HelixRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [mode, setMode] = useState<BacktestMode>("taker");
  const [replay, setReplay] = useState("data/replay/btc_l2_mini.csv");
  const [trades, setTrades] = useState("data/replay/btc_trades_mini.csv");
  const [initialCapital, setInitialCapital] = useState(10000);
  const [notional, setNotional] = useState(200);
  const [intervalMs, setIntervalMs] = useState(5);
  const [maxActions, setMaxActions] = useState(4000);
  const [makerTtlMs, setMakerTtlMs] = useState(2000);
  const [advHorizonMs, setAdvHorizonMs] = useState(100);
  const [advFatalMissing, setAdvFatalMissing] = useState(false);

  useEffect(() => {
    api
      .get<AlphaPayload>("/api/alpha")
      .then((res) => {
        setAlphaCode(res.data.code);
        setEngineReady(res.data.engine.binaryExists);
        setReplays(res.data.datasets.replays ?? []);
        setTradeFiles(res.data.datasets.trades ?? []);
        setMode(res.data.defaults.mode);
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
        setAlphaCode("// Could not load Helix API metadata. Start FastAPI on port 8000.");
      });
  }, []);

  const requestPayload = useMemo(
    () => ({
      mode,
      replay,
      trades: mode === "no_actions" ? null : trades || null,
      initialCapital,
      notional,
      intervalMs,
      maxActions,
      makerTtlMs,
      advHorizonMs,
      advFatalMissing,
    }),
    [
      mode,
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

  const handleRunBacktest = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .post<BacktestResponse>("/api/backtest", requestPayload)
      .then((res) => {
        setMetrics(res.data.metrics);
        setChartData(res.data.chartData);
        setRun(res.data.run);
        setEngineReady(true);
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
  }, [requestPayload]);

  const handleViewReport = () => {
    const base = import.meta.env.DEV ? "" : "http://127.0.0.1:8000";
    const suffix = run ? `?run_id=${encodeURIComponent(run.runId)}` : "";
    window.open(`${base}/api/report${suffix}`, "_blank", "noopener,noreferrer");
  };

  return (
    <div className="trading-dashboard dark-mode">
      <header>
        <div>
          <h1>Helix Backtest Console</h1>
          <p>Deterministic replay, matching, fees, latency, and metrics</p>
        </div>
        <span className={engineReady ? "status-pill ready" : "status-pill"}>
          <ShieldCheck size={16} />
          {engineReady ? "Engine Ready" : "Build On Run"}
        </span>
      </header>

      <main className="dashboard-grid">
        <section className="card alpha-section">
          <h2>
            <BrainCircuit size={20} /> Helix Execution Contract
          </h2>
          <pre className="code-block">{run?.command ?? alphaCode}</pre>
        </section>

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

        <section className="card backtest-controls">
          <h2>
            <Target size={20} /> Backtest Configuration
          </h2>
          <div className="mode-tabs" role="group" aria-label="Backtest mode">
            <button
              type="button"
              className={mode === "taker" ? "tab active" : "tab"}
              onClick={() => setMode("taker")}
            >
              Taker
            </button>
            <button
              type="button"
              className={mode === "maker" ? "tab active" : "tab"}
              onClick={() => setMode("maker")}
            >
              Maker
            </button>
            <button
              type="button"
              className={mode === "no_actions" ? "tab active" : "tab"}
              onClick={() => setMode("no_actions")}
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
                disabled={mode === "no_actions"}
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
                disabled={mode === "no_actions"}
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
                disabled={mode === "no_actions"}
                onChange={(e) => setMaxActions(Number(e.target.value))}
              />
            </div>
            {mode === "maker" && (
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

          {mode === "maker" && (
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={advFatalMissing}
                onChange={(e) => setAdvFatalMissing(e.target.checked)}
              />
              Fail if adverse-selection horizon is missing
            </label>
          )}

          {error && <p className="error-banner">{error}</p>}
          <div className="action-row">
            <button
              type="button"
              className="primary-btn"
              onClick={handleRunBacktest}
              disabled={loading || !replay}
            >
              <Activity size={16} />
              {loading ? "Running..." : "Run Helix Backtest"}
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
              <h3>Sharpe 10s</h3>
              <p>{metrics.sharpe10s.toFixed(2)}</p>
            </div>
            <div className="metric-card identity">
              <h3>Identity Gate</h3>
              <p className={metrics.identityOk ? "positive" : "negative"}>
                {metrics.identityOk ? "OK" : "Failed"}
              </p>
            </div>
            <div className="metric-card">
              <h3>Fills</h3>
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
              <h3>Fees</h3>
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
              <div>
                <span>Fills</span>
                <code>{run.fillsPath}</code>
              </div>
            </div>
          </section>
        )}

        {chartData.length > 0 && (
          <section className="card chart-section">
            <h2>PnL Curve</h2>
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
