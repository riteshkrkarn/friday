import { useEffect, useRef, useState } from 'react';
import { Check, X } from 'lucide-react';
import { dates, displayDate, localDay, modes } from './hackathons';
import type { Choice, Existing, Hackathon, Mode, Profile, Tracking } from './hackathons';

export function TrackForm({ event, action, items, busy, cancel, save }: {
  event: Hackathon;
  action: Tracking;
  items: Existing[];
  busy: boolean;
  cancel: () => void;
  save: (choice: Choice) => void;
}) {
  const { registration, submission, start, end } = dates(event);
  const joining = action === 'joined';
  const previous = event.item;
  const changingToJoined = joining && previous?.status === 'open';
  const suggestion = !joining && registration ? registration : submission;
  const suggested = suggestion ? localDay(suggestion) : '';
  const initial = previous && !changingToJoined ? previous.due_date || '' : suggested;
  const [due, setDue] = useState(initial);
  // Preserve the version the user reviewed even if Today polls during editing.
  const [selected, setSelected] = useState<Existing>();
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    form.current?.scrollIntoView?.({ block: 'nearest' });
  }, []);
  const stale = selected && !items.some(i => i.id === selected.id && i.updatedAt === selected.updatedAt);
  const sameTitle = items.some(i => i.title.toLowerCase() === event.title.toLowerCase());
  return (
    <form ref={form} className="hf-edit" aria-label={'Track ' + event.title} onSubmit={e => {
      e.preventDefault();
      if (!busy && !stale) save({
        action, due_date: due || null,
        ...(selected && { item_id: selected.id, item_version: selected.updatedAt }),
      });
    }}>
      <div className="hf-row">
        <strong>{joining ? 'Mark as joined' : 'Mark as interested'}</strong>
        <button type="button" className="tn-icon-btn" onClick={cancel} aria-label="Cancel tracking" disabled={busy}>
          <X size={16} />
        </button>
      </div>
      <p>{joining ? 'Joined marks your progress in Friday. Register on the event site.' : 'Save this event in Today with an optional deadline.'}</p>
      <div className="hf-dates">
        {registration && <span>Apply by {displayDate(registration)}</span>}
        {submission && <span>Submit by {displayDate(submission)}</span>}
        {start && <span>Starts {displayDate(start)}</span>}
        {end && <span>Ends {displayDate(end)}</span>}
      </div>
      {changingToJoined && previous.due_date && (
        <p>Your current due date is {displayDate(previous.due_date)}. {due ? 'Saving replaces it.' : 'Saving clears it.'}{' '}
          <button type="button" className="tn-link" onClick={() => setDue(previous.due_date!)}>Keep current date</button>
        </p>
      )}
      {!previous && sameTitle && <p>There’s a hackathon with this title in Today. Select it below to avoid a duplicate.</p>}
      {stale && <p role="alert">That item changed. Cancel and reopen this form to review it.</p>}
      <div className="hf-fields">
        {!previous && items.length > 0 && (
          <label>Today item
            <select className="tn-select" value={selected?.id ?? ''} onChange={e => {
              const existing = items.find(i => i.id === e.target.value);
              setSelected(existing);
              setDue(existing ? existing.dueDate || '' : initial);
            }}>
              <option value="">Create a new hackathon</option>
              {items.map(i => <option key={i.id} value={i.id}>{i.title} · {i.dueDate || 'Undated'} · {i.id.slice(-4)}</option>)}
            </select>
          </label>
        )}
        <label className="hf-due">Due date in Today
          <input type="date" className="tn-input" value={due} onChange={e => setDue(e.target.value)} />
        </label>
        <div className="hf-buttons">
          {suggested && due !== suggested && (
            <button className="tn-link" type="button" onClick={() => setDue(suggested)}>Use {suggested}</button>
          )}
          {due && <button type="button" className="tn-link" onClick={() => setDue('')}>Clear date</button>}
          <button type="submit" className="tn-btn tn-btn-primary" disabled={busy || stale}>
            <Check size={15} /> {busy ? 'Saving…' : 'Save to Today'}
          </button>
        </div>
      </div>
    </form>
  );
}

const split = (value: string) => [...new Set(value.split(',').map(term => term.trim()).filter(Boolean))];
const fields = [
  ['locations', 'Locations', 'India, Singapore'],
  ['topics', 'Topics', 'AI, HealthTech'],
  ['keywords', 'Keywords', 'Robotics, climate'],
] as const;

export function ProfileForm({ profiles, busy, save, close }: {
  profiles: Record<string, Profile>;
  busy: boolean;
  save: (name: string, profile: Profile | null) => void;
  close: () => void;
}) {
  const [current, setCurrent] = useState(Object.keys(profiles)[0] || '');
  const [confirm, setConfirm] = useState(false);
  const [problem, setProblem] = useState('');
  const profile = profiles[current];
  return (
    <section className="hf-edit" aria-label="Saved filters">
      <div className="hf-row">
        <strong>Saved filters</strong>
        <button type="button" className="tn-icon-btn" onClick={close} aria-label="Close saved filters"><X size={16} /></button>
      </div>
      <p>Use commas for alternatives. An event matches when it meets every filled field in any enabled filter.</p>
      <form key={current} onChange={() => { setProblem(''); setConfirm(false); }} onSubmit={e => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const name = current || String(data.get('name')).trim();
        const next = {
          enabled: data.has('enabled'), modes: data.getAll('modes') as Mode[],
          locations: split(String(data.get('locations'))), topics: split(String(data.get('topics'))),
          keywords: split(String(data.get('keywords'))),
        };
        if (!name) return setProblem('Give your filter a name.');
        if (!next.locations.length && !next.topics.length && !next.keywords.length && !next.modes.length)
          return setProblem('Choose a format or add at least one location, topic or keyword.');
        save(name, next);
      }}>
        <fieldset className="hf-fields" disabled={busy}>
          {Object.keys(profiles).length > 0 && (
            <label>Filter
              <select className="tn-select" value={current} onChange={e => { setCurrent(e.target.value); setConfirm(false); }}>
                {Object.entries(profiles).map(([name, p]) => <option key={name} value={name}>{name}{!p.enabled && ' (paused)'}</option>)}
                <option value="">+ New filter</option>
              </select>
            </label>
          )}
          {!current && <label>Filter name<input className="tn-input" name="name" required maxLength={80}
            onChange={e => e.target.setCustomValidity(Object.prototype.hasOwnProperty.call(profiles, e.target.value.trim()) ? 'Choose a different name.' : '')}
            placeholder="Weekend builds" /></label>}
          {fields.map(([key, label, placeholder]) => (
            <label key={key}>{label}
              <input className="tn-input" name={key} defaultValue={profile?.[key].join(', ')} placeholder={placeholder} />
            </label>
          ))}
        </fieldset>
        {problem && <p className="hf-error" role="alert">{problem}</p>}
        <div className="hf-row mt-4">
          <div className="hf-buttons">
            {(Object.keys(modes) as Mode[]).map(mode => (
              <label key={mode}><input type="checkbox" name="modes" value={mode} defaultChecked={profile?.modes.includes(mode)} /> {modes[mode]}</label>
            ))}
            <label><input type="checkbox" name="enabled" defaultChecked={profile?.enabled ?? true} /> Enabled</label>
          </div>
          <div className="hf-buttons">
            {current && <button type="button" className="tn-btn tn-btn-ghost" disabled={busy}
              onClick={() => confirm ? save(current, null) : setConfirm(true)}>{confirm ? 'Confirm delete' : 'Delete filter'}</button>}
            <button className="tn-btn tn-btn-primary" type="submit" disabled={busy}>Save filter</button>
          </div>
        </div>
      </form>
    </section>
  );
}
