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

interface Overview {
  day: string;
  quiet: boolean;
  scheduler_running: boolean;
  settings: { suggestions: boolean; pause_reminders: boolean };
  suggestions: Card[];
}

interface Props {
  items: readonly unknown[];
  rules: readonly unknown[];
  review: (kind: Card['kind'], source: string) => void;
}

export function AssistancePanel({ items, rules, review }: Props) {
  const [data, setData] = useState<Overview>();
  const [error, setError] = useState('');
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
        if (!Array.isArray(result.suggestions) || !result.settings || !result.day) throw new Error();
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
        </>
      )}
    </section>
  );
}
