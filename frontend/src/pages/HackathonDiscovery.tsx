import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Bookmark, Check, ChevronLeft, ChevronRight, Clock, RefreshCw, Search, SlidersHorizontal } from 'lucide-react';
import { toast } from 'sonner';
import { PageHeader } from '../components/transit';
import { ProfileForm, TrackForm } from './HackathonForms';
import { MatchSummary, ScheduleForm, useSchedule } from './HackathonSchedule';
import { dates, displayDate, localDay, modes, readCatalog, request, sources } from './hackathons';
import type { Catalog, Choice, Existing, Hackathon, Profile, Tracking } from './hackathons';
import './hackathons.css';

const tabs = ['All events', 'Matches', 'Possible', 'Tracking', 'Ignored'] as const;
type Tab = typeof tabs[number];
const pageSize = 12;

function includes(tab: Tab, event: Hackathon) {
  if (tab === 'Ignored') return event.ignored;
  if (event.ignored) return false;
  if (tab === 'Matches') return event.match === 'matched';
  if (tab === 'Possible') return event.match === 'possible';
  if (tab === 'Tracking') return !!event.item;
  return true;
}

function deadlineTime(event: Hackathon) {
  const { value } = dates(event);
  if (!value) return Infinity;
  return new Date(value.length === 10 ? value + 'T23:59:59' : value).getTime();
}

function Deadline({ event }: { event: Hackathon }) {
  const { value, label } = dates(event);
  const local = value && new Date(localDay(value) + 'T12:00:00');
  return (
    <div className="hf-deadline" title={value ? displayDate(value) : undefined}>
      <span>{label}</span>
      {local ? <time dateTime={value}>
        <b>{local.getDate()}</b> {local.toLocaleString(undefined, { month: 'short' })}
        {local.getFullYear() !== new Date().getFullYear() && <small> {local.getFullYear()}</small>}
        {value.length > 10 && <small>{new Date(value).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</small>}
      </time> : <b>—</b>}
    </div>
  );
}

function EventDetails({ event }: { event: Hackathon }) {
  const listing = event.listings[0];
  const { start, end } = dates(event);
  const shortWindow = event.listings.some(l => l.starts_at && l.ends_at &&
    Date.parse(l.ends_at) - Date.parse(l.starts_at) < 60 * 60 * 1000);
  const places = [listing.mode && modes[listing.mode], listing.location].filter(Boolean);
  const topics = [...new Set(event.listings.flatMap(l => l.topics))];
  return (
    <div className="hf-description">
      <div className="hf-source">
        {event.listings.map(l => <a key={l.source + l.url} href={l.url} target="_blank" rel="noopener noreferrer">{sources[l.source]} <ArrowUpRight size={13} /></a>)}
        {places.length > 0 && <span>{places.join(' · ')}</span>}
      </div>
      <h2><a href={listing.url} target="_blank" rel="noopener noreferrer">{event.title}</a></h2>
      {topics.length > 0 && <p>{topics.join(' · ')}</p>}
      {start && <p>Starts {displayDate(start)}{end && ' · Ends ' + displayDate(end)}</p>}
      {shortWindow && <p><strong>Check the schedule on the event site.</strong> The feed lists less than an hour.</p>}
      {event.profile && (
        <p className="hf-reason">{event.match === 'matched' ? 'Matches ' : 'Possible match for '}{event.profile}
          {event.reasons.map(reason => ' · ' + reason.replace('in_person', 'in person'))}
          {event.missing.length > 0 && ' · Missing ' + event.missing.join(', ')}
        </p>
      )}
      {event.item && <p className="hf-reason">
        {{ open: 'Interested', in_progress: 'Joined', done: 'Completed', archived: 'Archived' }[event.item.status]}
        {event.item.due_date && ' · Due ' + displayDate(event.item.due_date)}
      </p>}
      {event.dates_changed && <p role="status">Event dates changed. Review your saved deadline.</p>}
    </div>
  );
}

export function HackathonDiscovery({ items, canTrack, retryItems, onTracked, onViewItem }: {
  items: Existing[];
  canTrack: boolean;
  retryItems?: () => void;
  onTracked: (item: Record<string, unknown>) => void;
  onViewItem: (id: string) => void;
}) {
  const { status } = useSchedule();
  const [scheduling, setScheduling] = useState(false);
  const [catalog, setCatalog] = useState<Catalog>();
  const [profiles, setProfiles] = useState<Record<string, Profile>>({});
  const [tab, setTab] = useState<Tab>('All events');
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<{ id: string; action: Tracking }>();
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('');
  const [source, setSource] = useState('');
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const requestId = useRef(0);
  const results = useRef<HTMLDivElement>(null);

  const load = useCallback(async (message = '') => {
    const id = ++requestId.current;
    try {
      const [data, filters] = await Promise.all([readCatalog(), request<Record<string, Profile>>('/profiles')]);
      if (requestId.current !== id) return;
      const now = Date.now();
      // Upcoming first, then passed cutoffs and finally undated events.
      const group = (time: number) => !Number.isFinite(time) ? 2 : time < now ? 1 : 0;
      data.events.sort((a, b) => {
        const left = deadlineTime(a);
        const right = deadlineTime(b);
        return group(left) - group(right) || left - right || a.title.localeCompare(b.title);
      });
      setCatalog(data);
      setProfiles(filters);
      setError(message);
    } catch {
      if (requestId.current === id) setError('Could not load hackathons. Check that Friday is running and retry.');
    }
  }, []);

  useEffect(() => {
    void load();
    return () => { requestId.current++; };
  }, [load]);

  // Keep edits intact when a scheduled sync finishes with the page open.
  const lastRun = useRef(status?.last_run_day);
  useEffect(() => {
    if (!status || busy || form || editing) return;
    if (lastRun.current !== undefined && lastRun.current !== status.last_run_day) void load();
    lastRun.current = status.last_run_day;
  }, [status, busy, form, editing, load]);

  async function run(key: string, operation: () => Promise<void>) {
    if (busy) return;
    setBusy(key);
    setError('');
    try {
      await operation();
      setForm(undefined);
      await load();
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Unable to confirm this change.';
      toast.error(message);
      setForm(undefined);
      await load(message);
    } finally {
      setBusy('');
    }
  }

  function choose(event: Hackathon, change: Choice) {
    return run(event.id, async () => {
      const receipt = await request<{ action: string; item: Record<string, unknown> | null }>('/actions', 'POST',
        { event_id: event.id, revision: event.revision, ...change });
      const tracking = change.action === 'interested' || change.action === 'joined';
      if (receipt.action !== change.action || (tracking && !receipt.item?.id)) throw new Error('Reload to check this change.');
      if (tracking && receipt.item) {
        onTracked(receipt.item);
        toast.success('Saved in Today');
      } else {
        toast.success(change.action === 'restore' ? 'Event restored' : event.item
          ? 'Hidden from discovery. Your Today item and reminders are unchanged.'
          : 'Hidden from discovery. Restore it in Ignored.');
      }
    });
  }

  function reset() { setPage(0); setForm(undefined); }
  function saveProfile(name: string, profile: Profile | null) {
    void run('profile', async () => {
      await request('/profiles/' + encodeURIComponent(name), profile ? 'PUT' : 'DELETE', profile);
      setEditing(false);
      setTab(profile?.enabled ? 'Matches' : 'All events');
      reset();
      toast.success(profile ? 'Filter saved' : 'Filter deleted');
    });
  }

  const search = query.trim().toLowerCase();
  const filtered = (catalog?.events || []).filter(e =>
    (!source || e.listings.some(l => l.source === source)) &&
    (!mode || e.listings.some(l => l.mode === mode)) &&
    (!search || [e.title, ...e.listings.flatMap(l => [l.location, ...l.topics])].join(' ').toLowerCase().includes(search)));
  const events = filtered.filter(e => includes(tab, e));
  const index = Math.min(page, Math.max(0, Math.ceil(events.length / pageSize) - 1));
  const linked = new Set(catalog?.events.map(e => e.item?.id));
  const available = items.filter(i => !linked.has(i.id));
  const active = Object.values(profiles).filter(p => p.enabled).length;
  const feeds = Object.keys(sources) as Array<keyof typeof sources>;
  const empty = !catalog?.total;
  const noProfile = !active && (tab === 'Matches' || tab === 'Possible');
  const refresh = () => run('refresh', async () => {
    const result = await request<{status: string}>('/refresh', 'POST');
    if (result.status === 'ok') toast.success('Hackathons refreshed');
    reset();
  });

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="tn-page">
        <div className="tn-page-inner hf">
          <PageHeader title="Discover hackathons" meta={catalog && (
            <span className="hf-feed">{feeds.map(s => {
              const info = catalog.sources[s];
              return <span key={s}>{sources[s]} · {info.listing_count} {info.last_success_at
                ? ' · Updated ' + new Date(info.last_success_at).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
                : ' · No refresh yet'}</span>;
            })}</span>
          )} actions={<>
            <button className="tn-btn" aria-expanded={scheduling} disabled={!!busy}
              onClick={() => { setScheduling(!scheduling); setEditing(false); }}>
              <Clock size={15} /> {status?.enabled ? 'Daily · ' + status.local_time : 'Schedule'}
            </button>
            <button className="tn-btn" aria-expanded={editing} disabled={!!busy || !catalog}
              onClick={() => { setEditing(!editing); setScheduling(false); }}>
              <SlidersHorizontal size={15} /> Saved filters{active > 0 && ' (' + active + ')'}
            </button>
            <button className="tn-btn tn-btn-primary" onClick={refresh} disabled={!!busy}>
              <RefreshCw size={15} /> {busy === 'refresh' ? 'Refreshing…' : 'Refresh'}
            </button>
          </>} />
          {scheduling && <ScheduleForm close={() => setScheduling(false)} />}
          <MatchSummary />
          {error && <p className="hf-error" role="alert">{error} <button className="tn-link" onClick={() => void load()}>Reload</button></p>}
          {catalog && !canTrack && <p role="status" className="mb-3 text-sm">
            {retryItems ? <>Couldn't load tracked hackathons. <button className="tn-link" onClick={retryItems}>Retry</button></> : 'Loading tracked hackathons…'}
          </p>}
          {catalog && feeds.map(s => catalog.sources[s].error && (
            <p key={s} role="status" className="hf-error">{sources[s]} refresh failed. {catalog.sources[s].error}. {catalog.sources[s].last_success_at && 'Showing saved results.'}</p>
          ))}
          {editing && <ProfileForm profiles={profiles} close={() => setEditing(false)} busy={!!busy} save={saveProfile} />}
          <div className="hf-tools">
            <label className="relative">
              <Search aria-hidden size={16} className="absolute left-3 top-2.5" />
              <input type="search" className="tn-input" aria-label="Search hackathons" placeholder="Search events, topics or locations"
                value={query} onChange={e => { setQuery(e.target.value); reset(); }} />
            </label>
            <select aria-label="Platform" className="tn-select" value={source} onChange={e => { setSource(e.target.value); reset(); }}>
              <option value="">All platforms</option>
              {feeds.map(s => <option key={s} value={s}>{sources[s]}</option>)}
            </select>
            <select aria-label="Event format" className="tn-select" value={mode} onChange={e => { setMode(e.target.value); reset(); }}>
              <option value="">All formats</option>
              {Object.entries(modes).map(([m, label]) => <option key={m} value={m}>{label}</option>)}
            </select>
          </div>
          <div className="tn-tabs hf-tabs" role="group" aria-label="Discovery views" ref={results}>
            {tabs.map(t => <button key={t} type="button" className="tn-tab" aria-pressed={tab === t}
              onClick={() => { setTab(t); reset(); }}>{t} <span className="tn-mono">{filtered.filter(e => includes(t,e)).length}</span></button>)}
          </div>
          {!catalog && !error && <p className="py-8" role="status">Loading hackathons…</p>}
          {catalog && !events.length && <div className="hf-empty">
            <h2>{empty ? 'Find your first hackathon' : noProfile ? 'Choose what you’re looking for' : 'No events in this view'}</h2>
            <p>{empty ? 'Refresh to fetch public events from Devpost and Devfolio.' : noProfile ? 'Create a filter for formats, locations, topics or keywords.' :
              tab === 'Tracking' ? 'Mark an event Interested or Joined to track it in Today.' :
              tab === 'Ignored' ? 'Events you ignore will appear here.' : 'Try another search or adjust your filters.'}</p>
            {noProfile && !empty && <button className="tn-link" onClick={() => setEditing(true)}>Create filter</button>}
            {(query || source || mode) && <button className="tn-link" onClick={() => { setQuery(''); setSource(''); setMode(''); reset(); }}>Clear search and filters</button>}
          </div>}
          <ul aria-label="Hackathons" aria-busy={!!busy}>
            {events.slice(index * pageSize, (index + 1) * pageSize).map(event => {
              const item = event.item;
              const joined = item?.status === 'in_progress';
              const closed = item && ['done', 'archived'].includes(item.status);
              const openForm = (action: Tracking) => setForm({ id: event.id, action });
              return <li key={event.id} className="hf-event">
                <Deadline event={event} />
                <EventDetails event={event} />
                <div className="hf-actions">
                  {event.ignored ? (
                    <button className="tn-btn" disabled={!!busy} onClick={() => choose(event, { action: 'restore' })}>Restore</button>
                  ) : <>
                    {!closed && <>
                      <button className="tn-btn" disabled={!!busy || !canTrack} onClick={() => openForm(joined ? 'joined' : 'interested')}>
                        <Bookmark size={14} /> {item ? 'Review date' : 'Interested'}
                      </button>
                      {!joined && <button className="tn-btn" disabled={!!busy || !canTrack} onClick={() => openForm('joined')}>
                        <Check size={15} /> Joined
                      </button>}
                    </>}
                    {item && item.status !== 'archived' && <button className="tn-link" onClick={() => onViewItem(item.id)}>View in Today</button>}
                    <button className="tn-btn tn-btn-ghost" disabled={!!busy} title="Hide from discovery only"
                      onClick={() => choose(event, { action: 'ignore' })}>Ignore</button>
                  </>}
                </div>
                {form?.id === event.id && <TrackForm key={form.action} event={event} action={form.action}
                  items={available} busy={!!busy || !canTrack} cancel={() => setForm(undefined)} save={change => choose(event, change)} />}
              </li>;
            })}
          </ul>
          {events.length > pageSize && <div className="hf-row mt-5">
            <span className="tn-mono text-xs">{index * pageSize + 1}–{Math.min((index + 1) * pageSize, events.length)} of {events.length}</span>
            <div className="hf-buttons">
              {[-1, 1].map(step => <button className="tn-btn" key={step} disabled={step < 0 ? index === 0 : (index + 1) * pageSize >= events.length}
                onClick={() => { setPage(index + step); setForm(undefined); results.current?.scrollIntoView({ block: 'start' }); }}>
                {step < 0 ? <><ChevronLeft size={14} /> Previous</> : <>Next <ChevronRight size={14} /></>}
              </button>)}
            </div>
          </div>}
        </div>
      </div>
    </div>
  );
}
