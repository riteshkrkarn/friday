import { useEffect, useRef, useState, type ReactNode } from 'react';
import { antigravityQuota, type QuotaWindow } from '../lib/antigravity';
import { ChevronDown, Cloud, Cpu, Gauge, Layers, Orbit, Radio, RefreshCw, Sparkles, Search, Zap } from 'lucide-react';
import { PageHeader } from '../components/transit';
import { modelDisplayName } from '../lib/model-catalogue';
import { useQuotas, type Compression, type CreditBudget, type Metric, type Model, type Provider,
  type Rolling, type RollingModel, type Workers } from '../components/Dashboard/useQuotas';
import './QuotasPage.css';

const providers = {
  groq: { title: 'Groq', icon: Zap },
  cloudflare: { title: 'Cloudflare', icon: Cloud },
  nvidia: { title: 'NVIDIA NIM', icon: Cpu },
  vaaya: { title: 'Vaaya', icon: Layers },
  nabh: { title: 'Nabh', icon: Orbit },
  freemodel: { title: 'FreeModel', icon: Radio },
  sarvam: { title: 'Sarvam', icon: Sparkles },
};
const fmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const number = (n: number) => n > 0 && n < 0.001 ? '<0.001' : fmt.format(n);
const localTime = (at: number) => new Date(at * 1000).toLocaleTimeString();
const label = (id: string) => modelDisplayName(id).replace(/ \((Cloudflare|Vaaya|Nabh|Sarvam|FreeModel)\)$/, '');

function waitTime(seconds: number) {
  const n = Math.ceil(seconds);
  if (n <= 0) return 'Refresh due';
  if (n < 60) return n + 's';
  if (n < 3600) return Math.floor(n / 60) + 'm ' + n % 60 + 's';
  return Math.floor(n / 3600) + 'h ' + Math.floor(n / 60) % 60 + 'm';
}

function Clock({ at, now }: { at: number; now: number }) {
  const date = new Date(at * 1000);
  return <time dateTime={date.toISOString()} title={date.toLocaleString()}>
    {waitTime(at - now)} <span>· {localTime(at)}</span>
  </time>;
}

function Meter({ used, limit }: { used: number; limit: number }) {
  const percent = Math.min(100, 100 * used / limit);
  return <span className="quota-meter" aria-hidden="true" data-full={percent >= 100}>
    <i style={{ width: percent + '%' }} />
  </span>;
}

function Gateway({ id, selected, select, children }: {
  id: Provider; selected: boolean; select: () => void; children: ReactNode;
}) {
  const { title, icon: Icon } = providers[id];
  return <button type="button" className="quota-gateway" data-provider={id}
    aria-pressed={selected} onClick={select}>
    <span className="quota-name"><Icon size={18} aria-hidden />{title}</span>
    {children}
  </button>;
}

const credit = (budget: CreditBudget, value: number) =>
  budget.unit === 'INR' ? '\u20b9' + number(value) : number(value) + ' plan tokens';

function Wallet({ budget, provider, now }: { budget: CreditBudget; provider: Provider; now: number }) {
  return <div className="quota-pool">
    <strong>{credit(budget, budget.remaining)} left</strong>
    <span>{credit(budget, budget.used)} of {credit(budget, budget.limit)} used in Friday</span>
    {budget.held > 0 && <span>{credit(budget, budget.held)} reserved</span>}
    {budget.reset_at != null && <span>
      {provider === 'nabh' ? 'Monthly reset' : 'Next local release'} <Clock at={budget.reset_at} now={now} />
    </span>}
    <Meter used={budget.limit - budget.remaining} limit={budget.limit} />
  </div>;
}

function Summary({ data }: { data: Rolling }) {
  if (!data.enabled) return <span>Tracking off</span>;
  if (data.budget) return <span><strong>{credit(data.budget, data.budget.remaining)}</strong> left</span>;
  const daily = data.shared ? [data.shared.rpd] : data.models.map(m => m.metrics.rpd);
  const known = daily.length > 0 && daily.every(m => m.remaining != null);
  const total = daily.reduce((n, m) => n + (known ? m.remaining! : m.used), 0);
  return <span><strong>{number(total)}</strong> {known ? 'requests left' : 'requests'} · 24h</span>;
}

function Usage({ metric }: { metric: Metric }) {
  // A provider can see more traffic than Friday. Match the bar and used
  // count to the tighter balance, retaining local counts in the details.
  const used = metric.limit != null && metric.remaining != null
    ? Math.max(metric.used, metric.limit - metric.remaining) : metric.used;
  const provider = metric.provider_remaining != null && metric.remaining === metric.provider_remaining;
  return <span className="quota-usage">
    <span><b>{number(used)}</b>{metric.limit != null && ' / ' + number(metric.limit)}</span>
    {metric.limit != null && <Meter used={used} limit={metric.limit} />}
    {metric.remaining != null && <span data-empty={metric.remaining === 0}>
      {number(metric.remaining)} left · {provider ? 'Groq estimate' : 'Local'}
    </span>}
  </span>;
}

function Timing({ metric, now }: { metric: Metric; now: number }) {
  return <div className="quota-timing">
    {metric.provider_reset_at != null && <span>
      Provider estimate · {number(metric.provider_remaining!)} left · resets <Clock at={metric.provider_reset_at} now={now} />
    </span>}
    {metric.next_at != null && <span>Next local release <Clock at={metric.next_at} now={now} /></span>}
    {metric.reset_at != null && metric.reset_at !== metric.next_at &&
      <span>Window clears <Clock at={metric.reset_at} now={now} /></span>}
    {!metric.next_at && !metric.provider_reset_at && 'No pending reset'}
  </div>;
}

function Name({ model }: { model: Model }) {
  return <span className="quota-model">
    <b>{label(model.id)}</b><span>{model.role}</span>
  </span>;
}

const units = { rpd: 'Requests · 24h', tpd: 'Tokens · 24h', rpm: 'Requests · 1m', tpm: 'Tokens · 1m' };

function RollingRow({ model, minute, now, shared = false, fixedDay, budget }: {
  model: RollingModel; minute: boolean; now: number; shared?: boolean; fixedDay?: boolean; budget?: CreditBudget;
}) {
  const m = model.metrics;
  const requests = minute ? m.rpm : m.rpd;
  const tokens = minute ? m.tpm : m.tpd;
  const reset = requests.provider_reset_at ?? tokens.provider_reset_at;
  const release = requests.next_at ?? tokens.next_at;
  const until = model.cooldown_until;
  const hasLimit = requests.remaining != null || tokens.remaining != null;
  const [open, setOpen] = useState(false);
  return <div className="quota-record">
    <button className="quota-row" type="button" aria-expanded={open} onClick={() => setOpen(v => !v)}>
      {shared ? <b>Shared pool</b> : <Name model={model} />}
      <span><span className="quota-mobile">Requests</span><Usage metric={requests} /></span>
      <span><span className="quota-mobile">Tokens</span><Usage metric={tokens} /></span>
      <span className="quota-reset" data-paused={!!until}>
        {until ? <>Cooling down <Clock at={until} now={now} /></> :
          reset ? <>Provider reset <Clock at={reset} now={now} /></> :
          fixedDay && !minute && release ? <>Daily reset <Clock at={release} now={now} /></> :
          !hasLimit ? (fixedDay ? 'Shared pool' : 'No model limit reported') :
          release ? <>Local release <Clock at={release} now={now} /></> : 'No pending reset'}
      </span>
      <ChevronDown className="quota-chevron" size={16} aria-hidden />
    </button>
    {open && <div className="quota-detail">
      {!shared && <code>{model.id}</code>}
      {!shared && budget && <p className="quota-note">
        {credit(budget, budget.models[model.id] ?? 0)} used in this budget period
      </p>}
      {(Object.keys(units) as (keyof typeof units)[]).map(key =>
        <div key={key}>
          <b>{fixedDay ? units[key].replace('24h', 'Today IST') : units[key]}</b>
          <span>{number(m[key].used)} in Friday{m[key].limit == null ? ' · No local limit' : ' · Limit ' + number(m[key].limit)}</span>
          <Timing metric={m[key]} now={now} />
        </div>
      )}
    </div>}
  </div>;
}

function RollingList({ data, minute, now, query, fixedDay }: {
  data: Rolling; minute: boolean; now: number; query: string; fixedDay?: boolean;
}) {
  const shared = data.shared;
  const pool = shared && Object.keys(units).some(k => shared[k as keyof typeof units].limit != null);
  const models = matching(data.models, query);
  return <>
    {data.cooldown_until && <p className="quota-notice">Gateway cooldown ends <Clock at={data.cooldown_until} now={now} /></p>}
    {shared && (['requests', 'tokens'] as const).map(unit => {
      const forecast = shared[unit];
      return forecast && <p key={unit} className="quota-note">Gateway estimate · {number(forecast.remaining)} {unit} left · resets <Clock at={forecast.reset_at} now={now} /></p>;
    })}
    <div className="quota-row quota-columns"><span>Model</span><span>Requests</span><span>Tokens</span><span>Reset / release</span></div>
    {pool && <RollingRow fixedDay={fixedDay} shared model={{ id: '', role: '', metrics: shared, cooldown_until: data.cooldown_until ?? null }} minute={minute} now={now} />}
    {models.map(model => <RollingRow fixedDay={fixedDay} key={model.id} model={model} budget={data.budget} minute={minute} now={now} />)}
    {!models.length && <NoResults query={query} />}
  </>;
}

function matching<T extends Model>(models: T[], query: string) {
  return models.filter(m => [m.id, label(m.id), m.role].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
}

function NoResults({ query }: { query: string }) {
  return <p className="quota-notice">{query.trim() ? 'No matching models. Try a different name.' : 'No models discovered yet.'}</p>;
}

function WorkerList({ data, now, query }: { data: Workers; now: number; query: string }) {
  const pool = data.shared!;
  const models = matching(data.models, query);
  return <>
    <div className="quota-pool">
      <div><b>{number(pool.used)} / {number(pool.limit)} Neurons</b> · {number(pool.remaining)} left</div>
      <div>Resets at 00:00 UTC · <Clock at={pool.reset_at} now={now} /></div>
      <Meter used={pool.used} limit={pool.limit} />
    </div>
    {pool.unattributed > 0 && <p className="quota-note">
      {number(pool.unattributed)} Neurons are included in the total without a model breakdown.
    </p>}
    <div className="quota-row quota-columns"><span>Model</span><span>Requests</span><span>Neurons used</span><span>Reserved</span></div>
    {models.map(model => <div className="quota-record" key={model.id}>
      <div className="quota-row" title={model.id}>
        <Name model={model} />
        <span><span className="quota-mobile">Requests</span>{number(model.requests)}</span>
        <span><span className="quota-mobile">Neurons used</span>{number(model.used)}</span>
        <span><span className="quota-mobile">Reserved</span>{number(model.held)}</span>
      </div>
    </div>)}
    {!models.length && <NoResults query={query} />}
  </>;
}

function ContextUsage({ rows, provider }: { rows?: Compression[] | null; provider: Provider }) {
  const entries = rows?.filter(row => row.provider === provider) ?? [];
  const total = (field: 'original' | 'optimized' | 'recoveries' | 'steps') =>
    entries.reduce((sum, row) => sum + row[field], 0);
  const original = total('original');
  const optimized = total('optimized');
  const delta = original - optimized;
  const percent = original ? Math.round(1000 * Math.abs(delta) / original) / 10 : 0;
  return <section className="quota-compression" aria-label="Chat compression">
    <div className="quota-context-head">
      <h3>Chat compression</h3><span>{providers[provider].title} · Last 24 hours</span>
    </div>
    {!rows ? <p className="quota-note">Compression estimates require local AI usage tracking.</p> :
      !entries.length ? <p className="quota-note">No measured Chat steps on this gateway yet.</p> :
        <details>
          <summary>
            <span><strong>{number(Math.abs(delta))}</strong> estimated input tokens {delta >= 0 ? 'saved' : 'added'} ({percent}%)</span>
            <span className="quota-context-track" aria-hidden>
              <i style={{ width: Math.min(100, optimized / Math.max(1, original) * 100) + '%' }} />
            </span>
            <span>{number(original)} → {number(optimized)} <ChevronDown size={15} aria-hidden /></span>
          </summary>
          {entries.map(row => <div key={row.model} className="quota-context-model">
            <span>{label(row.model)}</span>
            <span>{number(row.original)} → {number(row.optimized)} tokens</span>
          </div>)}
          <p className="quota-note">{number(total('steps'))} successful model steps · {number(total('recoveries'))} excerpt lookups.
            {' '}Estimates compare full and prepared prompts, including tools. Provider counters use separate measurements.</p>
        </details>}
  </section>;
}

function AntigravityUsage() {
  const [report, setReport] = useState<{ windows: QuotaWindow[]; at: Date }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function check() {
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    try {
      const windows = await antigravityQuota(controller.signal);
      setReport({ windows, at: new Date() });
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : 'Could not check Antigravity.');
      }
    } finally {
      setBusy(false);
    }
  }

  return <section className="quota-antigravity" aria-label="Antigravity plan">
    <div className="quota-toolbar">
      <h2>Antigravity <span>Google plan</span></h2>
      <button className="tn-btn" type="button" disabled={busy} onClick={() => void check()}>
        <RefreshCw size={15} aria-hidden />{busy ? 'Checking…' : 'Check Antigravity'}
      </button>
    </div>
    <p className="quota-note" role="status">
      {report ? 'Last checked ' + report.at.toLocaleString() : 'Check on demand with the local agy CLI.'}
      {' '}Use /agy in Chat for public research. AI credit overages are off for Friday.
    </p>
    {error && <p className="quota-notice" role="alert">{error}</p>}
    {report?.windows.map(({ name, remaining, reset_at }, i) =>
      <div className="quota-pool" key={i}>
        <span>{name} · <strong>{number(remaining * 100)}%</strong> · {number((1 - remaining) * 100)}% used</span>
        <time dateTime={reset_at}>Resets {new Date(reset_at).toLocaleString()}</time>
        <Meter used={1 - remaining} limit={1} />
      </div>)}
  </section>;
}

export function QuotasPage() {
  const { snapshot, error, busy, refresh, now } = useQuotas();
  const [provider, setProvider] = useState<Provider>('groq');
  const [minute, setMinute] = useState(false);
  const [query, setQuery] = useState('');
  const data = snapshot?.enabled ? snapshot : null;
  const group = data?.[provider];
  const worker = provider === 'cloudflare';
  const vaaya = provider === 'vaaya';
  return <div className="flex-1 overflow-y-auto">
    <div className="tn-page">
      <div className="tn-page-inner quota-page" data-provider={provider}>
        <PageHeader title="Model quotas" description="Track usage, remaining capacity and resets across Friday’s gateways."
          actions={<>
            {data && <span className="quota-status" data-stale={!!error}>
              {error ? 'Last updated' : 'Live'} · {localTime(data.as_of)}
            </span>}
            <button className="tn-btn" type="button" disabled={busy} onClick={() => void refresh()}>
              <RefreshCw size={15} aria-hidden />Refresh
            </button>
          </>} />
        {error && <p className="quota-notice" role="alert">{error} {data && 'Showing the last snapshot.'}</p>}
        {!snapshot && !error && <p role="status">Loading quota data…</p>}
        {snapshot && !snapshot.enabled && <p className="quota-notice">Quota tracking is off. Configure provider limits in your Friday profile.</p>}
        {data && group && <>
          <div className="quota-gateways" role="group" aria-label="Select a gateway">
            {(Object.keys(providers) as Provider[]).filter(id => data[id]).map(id =>
              <Gateway id={id} key={id} selected={provider === id} select={() => { setProvider(id); setQuery(''); }}>
                {id === 'cloudflare'
                  ? (data.cloudflare.shared ? <span><strong>{number(data.cloudflare.shared.remaining)}</strong> Neurons left</span> : <span>Tracking off</span>)
                  : id === 'vaaya' && data.vaaya?.shared
                    ? <span><strong>{number(data.vaaya.shared.tpd.remaining!)}</strong> tokens left</span>
                    : <Summary data={data[id]!} />}
              </Gateway>
            )}
          </div>
          <section aria-label={providers[provider].title + ' quotas'}>
            <div className="quota-toolbar">
              <h2>{providers[provider].title}<span>{group.models.length} {group.models.length === 1 ? 'model' : 'models'}</span></h2>
              {group.enabled && <div className="quota-controls">
                <label className="quota-search"><Search size={15} aria-hidden />
                  <input type="search" placeholder="Find a model" aria-label="Find a model"
                    value={query} onChange={e => setQuery(e.target.value)} />
                </label>
                {!worker && <div className="quota-windows" role="group" aria-label="Usage window">
                  <button type="button" aria-pressed={!minute} onClick={() => setMinute(false)}>{vaaya ? 'Today (IST)' : '24 hours'}</button>
                  <button type="button" aria-pressed={minute} onClick={() => setMinute(true)}>1 minute</button>
                </div>}
              </div>}
            </div>
            {!group.enabled ? <p className="quota-notice">Tracking is off for this gateway. Check the provider settings in your Friday profile.</p> :
              <>
                <p className="quota-note">{worker
                  ? 'All models share one UTC-day budget. Reservations count until Cloudflare reports a final cost.'
                  : vaaya
                    ? 'All four free models share one token budget. It resets at midnight IST. The request limit rolls over one minute.'
                  : provider === 'nabh'
                    ? 'Public Chat only. The monthly credit budget resets on the first of the month, India time. The table shows rolling request and token usage.'
                  : provider === 'freemodel'
                    ? 'Public Chat only. Friday estimates weighted plan tokens over the last 30 days. Your account cycle can differ. Claim free tokens in FreeModel.'
                  : provider === 'sarvam'
                    ? 'Manual public Chat only. The one-time credit budget never resets. Friday estimates spend at published model rates.'
                  : provider === 'groq'
                    ? 'Each balance uses the lower of Friday’s rolling allowance and Groq’s latest estimate. Select a row for local usage and reset times.'
                    : 'NVIDIA limits can vary. Friday shows recorded usage and any reported limits or cooldowns. Select a row for details.'}</p>
                {'budget' in group && group.budget && <Wallet budget={group.budget} provider={provider} now={now} />}
                {worker ? <WorkerList data={data.cloudflare} query={query} now={now} /> :
                  <RollingList fixedDay={vaaya} key={provider} data={data[provider]!} query={query} minute={minute} now={now} />}
              </>}
          </section>
          <ContextUsage key={provider} rows={data.compression} provider={provider} />
          <footer><Gauge size={16} aria-hidden /><span>Refreshes every 15 seconds · Times shown in {Intl.DateTimeFormat().resolvedOptions().timeZone}.
            Usage includes reservations in this profile. Other clients may use the same account.</span></footer>
        </>}
        <AntigravityUsage />
      </div>
    </div>
  </div>;
}
