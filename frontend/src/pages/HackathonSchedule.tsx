import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { toast } from 'sonner';
import { displayDate, request } from './hackathons';

type Options = { enabled: boolean; local_time: string; alerts: boolean };
type Status = Options & {
  timezone: string;
  last_run_day: string | null;
  last_status: 'ok' | 'partial' | 'failed' | null;
  summary: {
    day: string;
    unread: boolean;
    events: Array<{ id: string; title: string; url: string }>;
  } | null;
};

const ScheduleContext = createContext<{
  status?: Status;
  failed: boolean;
  reload: () => void;
  update: (status: Status) => void;
}>({ failed: false, reload: () => {}, update: () => {} });

export const useSchedule = () => useContext(ScheduleContext);

// One local status request for both navigation and the discovery page.
// Opening Friday never calls the public feeds.
export function ScheduleProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>();
  const [failed, setFailed] = useState(false);
  const version = useRef(0);

  const update = useCallback((next: Status) => {
    version.current++;
    setStatus(next);
    setFailed(false);
  }, []);
  const reload = useCallback(async () => {
    const id = ++version.current;
    try {
      const next = await request<Status>('/schedule');
      if (version.current === id) update(next);
    } catch {
      if (version.current === id) setFailed(true);
    }
  }, [update]);

  useEffect(() => {
    void reload();
    window.addEventListener('focus', reload);
    return () => {
      version.current++;
      window.removeEventListener('focus', reload);
    };
  }, [reload]);

  useEffect(() => {
    if (!status?.enabled) return;
    const timer = window.setInterval(reload, 60000);
    return () => window.clearInterval(timer);
  }, [status?.enabled, reload]);

  return <ScheduleContext.Provider value={{ status, failed, reload, update }}>{children}</ScheduleContext.Provider>;
}

export function MatchBadge() {
  const summary = useSchedule().status?.summary;
  if (!summary?.unread) return null;
  const count = summary.events.length;
  return <span className="ml-auto tn-mono text-xs" aria-label={count + (count === 1 ? ' new match' : ' new matches')}>
    {count}
  </span>;
}

export function ScheduleForm({ close }: { close: () => void }) {
  const { status, failed, reload, update } = useSchedule();
  const [draft, setDraft] = useState<Options>();
  const [busy, setBusy] = useState(false);
  if (failed || !status) return <div className="hf-edit" role="status">
    {failed ? <>Could not load your schedule. <button className="tn-link" onClick={reload}>Retry</button></> : 'Loading schedule…'}
  </div>;
  const { enabled, local_time, alerts } = draft ?? status;
  const options = { enabled, local_time: local_time || status.local_time, alerts };
  const lastResult = { ok: 'Both sources updated', partial: 'One source failed', failed: 'Both sources failed' };

  return <form className="hf-edit" onSubmit={async event => {
    event.preventDefault();
    setBusy(true);
    try {
      update(await request<Status>('/schedule', 'PUT', options));
      toast.success('Schedule saved');
      close();
    } catch {
      toast.error('Could not save your schedule. Retry when Friday is online.');
    } finally {
      setBusy(false);
    }
  }}>
    <strong>Daily refresh</strong>
    <p>Friday checks both platforms while the server is running. If it misses the time, it checks on startup.</p>
    <fieldset disabled={busy} className="hf-schedule">
      <label><input type="checkbox" checked={enabled} onChange={e =>
        setDraft({ ...options, enabled: e.target.checked, alerts: e.target.checked && alerts })} />
        Refresh daily</label>
      <label><input className="tn-input" aria-label="Daily refresh time" type="time" required disabled={!enabled}
        value={local_time} onChange={e => setDraft({ ...options, local_time: e.target.value })} />
        Server time ({status.timezone})</label>
      <label><input type="checkbox" disabled={!enabled} checked={alerts} onChange={e =>
        setDraft({ ...options, alerts: e.target.checked })} />
        Alert me about new matches</label>
    </fieldset>
    <p>After a silent first sync, new matches from saved filters appear here once a day. Alerts follow your quiet hours and reminder pauses.</p>
    <div className="hf-row mt-4">
      <span className="text-xs">{status.last_run_day && status.last_status &&
        'Last run · ' + displayDate(status.last_run_day) + ' · ' + lastResult[status.last_status]}</span>
      <div className="hf-buttons">
        <button type="button" className="tn-btn tn-btn-ghost" disabled={busy} onClick={close}>Cancel</button>
        <button type="submit" className="tn-btn tn-btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save schedule'}</button>
      </div>
    </div>
  </form>;
}

export function MatchSummary() {
  const { status, update } = useSchedule();
  const summary = status?.summary;
  const [busy, setBusy] = useState(false);
  if (!summary?.unread) return null;
  const count = summary.events.length;
  return <div className="hf-edit hf-row">
    <details className="min-w-0">
      <summary className="cursor-pointer font-semibold">
        {count} new {count === 1 ? 'match' : 'matches'} · {displayDate(summary.day)}
      </summary>
      <ul className="mt-2 space-y-1">
        {summary.events.map(event => <li key={event.id}>
          <a className="tn-link" href={event.url} target="_blank" rel="noopener noreferrer">{event.title} ↗</a>
        </li>)}
      </ul>
    </details>
    <button className="tn-link" disabled={busy} onClick={async () => {
      setBusy(true);
      try {
        update(await request<Status>('/schedule/read?day=' + summary.day, 'POST'));
      } catch {
        toast.error('Could not mark matches as read. Try again.');
      } finally {
        setBusy(false);
      }
    }}>Mark as read</button>
  </div>;
}
