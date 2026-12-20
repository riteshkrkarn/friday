import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '../lib/api';
import { SectionHeading } from '../components/transit';

const root = '/v1/repetitions/';

type Card = {
  id: string;
  source_id: string;
  kind: 'deadline' | 'portfolio' | 'routine';
  title: string;
  reason: string;
};

const switches = {
  suggestions: 'Show suggestions',
  deadlines: 'Upcoming and overdue work',
  portfolio: 'Portfolio updates',
  routines: 'Routine suggestions',
  learning: 'Learn from new saves and brief requests',
  pause_reminders: 'Pause scheduled reminders',
};

type Settings = Record<keyof typeof switches, boolean> & {
  version: number;
  quiet_start: string;
  quiet_end: string;
  horizon_days: number;
};

interface Attempt {
  day: string;
  rule_id: string | null;
  status: 'delivered' | 'partial' | 'skipped' | 'unconfirmed';
  delivered_via: string[];
  unconfirmed: string[];
}

interface Overview {
  activity: Attempt[];
  day: string;
  quiet: boolean;
  scheduler_running: boolean;
  settings: Settings;
  suggestions: Card[];
}

interface Props {
  items: readonly unknown[];
  rules: readonly { id: string; pattern: string }[];
  review: (kind: Card['kind'], source: string) => void;
}

export function AssistancePanel({ items, rules, review }: Props) {
  const [data, setData] = useState<Overview>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const serial = useRef(0);

  useEffect(() => {
    if (busy) return;
    const load = async () => {
      const current = ++serial.current;
      try {
        const response = await apiFetch(root + 'assistance');
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (!Array.isArray(result.activity) || !Array.isArray(result.suggestions) || !result.settings || !result.day) throw new Error();
        if (current === serial.current) setData(result);
      } catch {
        if (current === serial.current) setData(undefined);
      }
    };
    void load();
    const timer = setInterval(load, 30000);
    window.addEventListener('focus', load);
    return () => {
      serial.current++;
      clearInterval(timer);
      window.removeEventListener('focus', load);
    };
  }, [items, rules, busy, refresh]);

  const respond = async (card: Card, decision: 'dismiss' | 'snooze') => {
    if (!data || busy) return;
    setBusy(true);
    setError('');
    try {
      const response = await apiFetch(root + 'suggestions/' + encodeURIComponent(card.id) + '/respond', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ day: data.day, decision }),
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (result.id !== card.id || result.decision !== decision) throw new Error();
      setData({ ...data, suggestions: data.suggestions.filter(c => c.id !== card.id) });
    } catch {
      setError('Could not confirm this choice. Check the refreshed suggestions.');
    } finally {
      setBusy(false);
    }
  };

  const save = async (form: HTMLFormElement) => {
    if (!data || busy) return;
    setNotice('');
    const values = new FormData(form);
    const settings = { ...data.settings };
    for (const key of Object.keys(switches) as (keyof typeof switches)[]) {
      settings[key] = values.has(key);
    }
    settings.quiet_start = String(values.get('start') || '');
    settings.quiet_end = String(values.get('end') || '');
    settings.horizon_days = Number(values.get('days'));
    if ((settings.quiet_start || settings.quiet_end) &&
        (!settings.quiet_start || !settings.quiet_end || settings.quiet_start === settings.quiet_end)) {
      setError('Choose two different quiet times or clear both.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const response = await apiFetch(root + 'assistance', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings),
      });
      if (!response.ok) throw new Error();
      const saved = await response.json();
      if (saved.version !== settings.version + 1 ||
          Object.entries(settings).some(([key, value]) => key !== 'version' && saved[key] !== value)) {
        throw new Error();
      }
      setData({ ...data, settings: saved, suggestions: [] });
      setNotice('Preferences saved.');
    } catch {
      setError('Could not verify these settings. Review the refreshed values before saving.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="today-suggestions" className="mt-8 text-[14px]">
      <SectionHeading as="h2" id="today-suggestions">Suggestions</SectionHeading>
      {error && <p role="alert" className="mt-2">{error}</p>}
      {!data ? (
        <p role="status" className="mt-2">Waiting for Friday.{' '}
          <button className="tn-link" onClick={() => setRefresh(v => v + 1)}>Refresh</button>
        </p>
      ) : (
        <>
          {data.suggestions.length === 0 && (
            <p className="mt-2" style={{ color: 'var(--color-text-secondary)' }}>
              {!data.settings.suggestions ? 'Suggestions are off.' :
                data.quiet ? 'Suggestions are paused during quiet hours.' : 'No suggestions right now.'}
            </p>
          )}
          {data.suggestions.map(card => (
            <div key={card.id} className="flex flex-wrap items-center justify-between gap-2 py-3"
              style={{ borderBottom: '1px solid var(--color-border)' }}>
              <div className="min-w-0 break-words">
                <strong>{card.title}</strong>
                <p className="text-[13px]" style={{ color: 'var(--color-text-secondary)' }}>{card.reason}</p>
              </div>
              <div className="flex flex-wrap gap-3 items-center">
                <button type="button" className="tn-btn tn-btn-sm" onClick={() => review(card.kind, card.source_id)}>
                  {card.kind === 'routine' ? 'Review routine' : 'Review item'}
                </button>
                <button type="button" disabled={busy} className="tn-link" onClick={() => respond(card, 'snooze')}>
                  Snooze until tomorrow
                </button>
                <button type="button" disabled={busy} className="tn-link" onClick={() => respond(card, 'dismiss')}>
                  Hide suggestion
                </button>
              </div>
            </div>
          ))}
          <details className="mt-3 text-[13px]">
            <summary className="cursor-pointer">
              Scheduled reminders · {!data.scheduler_running ? 'Scheduler stopped' :
                data.settings.pause_reminders ? 'Paused' : data.quiet ? 'Quiet hours' : 'Scheduler running'}
            </summary>
            <p className="mt-2" style={{ color: 'var(--color-text-secondary)' }}>
              {!data.scheduler_running && 'Approved reminders need a running scheduler. '}
              {data.activity.length ? 'Recent scheduled attempts, newest first.' : 'No scheduled attempts recorded.'}
            </p>
            <ol aria-label="Scheduled reminder activity">
              {data.activity.map(attempt => (
                <li key={attempt.day + (attempt.rule_id ?? 'digest')} className="py-2">
                  <strong>{attempt.day} · {attempt.rule_id ?
                    rules.find(r => r.id === attempt.rule_id)?.pattern || 'Routine' : 'Daily digest'}</strong>
                  <p>{({ delivered: 'Delivered', partial: 'Partly delivered', skipped: 'Skipped',
                    unconfirmed: 'Delivery unconfirmed' })[attempt.status]}</p>
                  {attempt.delivered_via.length > 0 && <p>Confirmed via {attempt.delivered_via.join(', ')}</p>}
                  {attempt.unconfirmed.length > 0 && <p>Unconfirmed via {attempt.unconfirmed.join(', ')}</p>}
                  {['partial', 'unconfirmed'].includes(attempt.status) &&
                    <p>Check the destination before sending again.</p>}
                </li>
              ))}
            </ol>
          </details>
          <details className="mt-3 text-[13px]">
            <summary className="cursor-pointer">Assistance preferences</summary>
            <form aria-label="Assistance preferences" key={data.settings.version} className="mt-3 space-y-3"
              onChange={() => setNotice('')}
              onSubmit={e => { e.preventDefault(); void save(e.currentTarget); }}>
              <fieldset disabled={busy} className="grid sm:grid-cols-2 gap-2">
                {(Object.keys(switches) as (keyof typeof switches)[]).map(key => (
                  <label key={key} className="inline-flex items-center gap-2">
                    <input type="checkbox" name={key} defaultChecked={data.settings[key]} />
                    {switches[key]}
                  </label>
                ))}
              </fieldset>
              <div className="flex flex-wrap items-end gap-3">
                <label>Days ahead
                  <input className="tn-input block w-20" type="number" required name="days" min={0} max={14}
                    defaultValue={data.settings.horizon_days} />
                </label>
                <label>Quiet from
                  <input className="tn-input block w-auto" type="time" name="start" defaultValue={data.settings.quiet_start} />
                </label>
                <label>Until
                  <input className="tn-input block w-auto" type="time" name="end" defaultValue={data.settings.quiet_end} />
                </label>
              </div>
              <p style={{ color: 'var(--color-text-secondary)' }}>
                Days ahead applies to suggestions. Quiet hours use the server’s local time and pause suggestions
                and scheduled delivery. Clear both times to disable them. Stopping learning keeps existing decisions.
              </p>
              <button type="submit" className="tn-btn tn-btn-sm" disabled={busy}>Save preferences</button>
              {notice && <span role="status" className="ml-3">{notice}</span>}
            </form>
          </details>
        </>
      )}
    </section>
  );
}
