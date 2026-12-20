import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '../lib/api';
import { SettingRow, Switch } from './SettingsRow';

const endpoint = '/v1/personal-memory';
const button = 'tn-btn tn-btn-sm';
const options = [
  ['capture', 'Capture memories', 'Review suggestions from your messages. Explicit “remember” requests are confirmed locally.'],
  ['cloud', 'Allow cloud processing', 'Only entries you mark as shared are eligible. This includes configured fallback providers.'],
  ['recall', 'Use shared memories in chat', 'Include relevant confirmed memories in model requests. Requires cloud processing.'],
  ['embeddings', 'Semantic search', 'Send queries and shared records to OpenAI for embeddings. Requires cloud processing and a server API key.'],
] as const;
type Preferences = Record<(typeof options)[number][0], boolean>;
type RecordInfo = {
  id: string; text: string; kind: string; confirmed: boolean; shared: boolean;
  occurred: number; learned: number; expires: number | null; valid_until: number | null;
  sources: {source: string; conversation: string}[];
  entities: {id: string; name: string; relation: string}[];
};
type Page = { settings?: Preferences; records: RecordInfo[]; more?: boolean; clarification?: string };

async function request<T>(path = '', method = 'GET', data?: unknown): Promise<T> {
  const response = await apiFetch(endpoint + path, {
    method, cache: 'no-store',
    headers: data ? { 'Content-Type': 'application/json' } : {},
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(typeof result?.detail === 'string' ? result.detail : 'Could not update personal memory.');
  }
  return result;
}

function MemoryEntry({ entry, change }: {
  entry: RecordInfo;
  change: (path: string, method: string, data?: object) => void;
}) {
  const [text, setText] = useState(entry.text);
  const [editing, setEditing] = useState(false);
  const [forgetting, setForgetting] = useState(false);
  const update = (action: string) => change('/' + entry.id, 'PATCH',
    ['correct', 'edit'].includes(action) ? { action, text } : { action });
  const state = entry.valid_until ? 'Historical' : !entry.confirmed
    ? (entry.expires ? 'Needs review' : 'Excluded') : entry.shared ? 'Shared' : 'Private';

  return (
    <li className="py-4 space-y-2 break-words" style={{ borderBottom: '1px solid var(--color-border)' }}>
      <div className="tn-mono text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        {state} · {entry.kind} · {new Date(entry.occurred * 1000).toLocaleDateString()}
      </div>
      <p className="text-[15px] whitespace-pre-wrap">{entry.text}</p>
      <details className="text-[13px]">
        <summary className="cursor-pointer">Sources and links</summary>
        <p>Saved {new Date(entry.learned * 1000).toLocaleString()} · {entry.id}</p>
        {entry.sources.map(s => <p key={JSON.stringify(s)}>{s.source} {s.conversation}</p>)}
        {entry.entities.map(e => <p key={e.id}>{e.relation} · {e.name}</p>)}
      </details>
      {forgetting ? (
        <div role="group" aria-label="Confirm forgetting" className="space-y-2 text-sm">
          <p>Forget all versions and their derived memories? Original chats and saved tasks will remain.</p>
          <button className={button + ' tn-btn-danger'} onClick={() => change('/' + entry.id, 'DELETE')}>Forget all versions</button>
          <button className={button} onClick={() => setForgetting(false)}>Cancel</button>
        </div>
      ) : editing ? (
        <div className="space-y-2 text-sm">
          <textarea className="tn-input w-full" aria-label="Memory text" maxLength={4000}
            value={text} onChange={e => setText(e.target.value)} />
          <p>Replace removes the old wording and links. Correct keeps a dated history. The new text starts private.</p>
          <div className="flex gap-2 flex-wrap">
            <button className={button} disabled={!text.trim()} onClick={() => update('edit')}>Replace</button>
            {!!entry.confirmed && !entry.valid_until &&
              <button className={button} disabled={!text.trim()} onClick={() => update('correct')}>Correct</button>}
            <button className={button} onClick={() => { setEditing(false); setText(entry.text); }}>Cancel</button>
          </div>
        </div>
      ) : (
        <div className="flex gap-2 flex-wrap">
          {!entry.confirmed && <button className={button} onClick={() => update('confirm')}>Confirm</button>}
          {!!entry.confirmed && <button className={button} onClick={() => update(entry.shared ? 'private' : 'share')}>
            {entry.shared ? 'Make private' : 'Allow sharing'}
          </button>}
          <button className={button} onClick={() => setEditing(true)}>Edit</button>
          {!!entry.confirmed && <button className={button} onClick={() => update('exclude')}>Exclude</button>}
          <button className={button + ' tn-btn-danger'} onClick={() => setForgetting(true)}>Forget</button>
        </div>
      )}
    </li>
  );
}

export function PersonalMemoryPanel() {
  const [prefs, setPrefs] = useState<Preferences>();
  const [page, setPage] = useState<Page>();
  const [offset, setOffset] = useState(0);
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const version = useRef(0);

  async function load(start = 0, search = '', mutation?: () => Promise<unknown>) {
    const current = ++version.current;
    setBusy(true);
    setError('');
    try {
      if (mutation) {
        await mutation();
        if (version.current !== current) return;
        setPage(undefined);
      }
      const next = search
        ? await request<Page>('/search', 'POST', { query: search })
        : await request<Page>('?offset=' + start);
      if (version.current !== current) return;
      if (next.settings) setPrefs(next.settings);
      setPage(next);
      setOffset(start);
    } catch (e) {
      if (version.current === current) setError(e instanceof Error ? e.message : 'Could not load memory.');
    } finally {
      if (version.current === current) setBusy(false);
    }
  }
  useEffect(() => {
    void load();
    return () => { ++version.current; };
  }, []);

  function change(path: string, method: string, data?: object) {
    void load(0, '', async () => {
      await request(path, method, data);
      if (path === '') setDraft('');
      setQuery('');
    });
  }
  return (
    <section className="py-4" aria-label="Personal memory" aria-busy={busy}>
      <h3 className="font-medium">Personal memory</h3>
      <p className="text-[13px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>
        Stored on this server. Search here stays local. These switches apply to saved memories.
        The messages you send in chat still go to your selected provider.
      </p>
      {error && <div role="alert" className="text-sm py-2">{error} <button className={button} onClick={() => void load()}>Retry</button></div>}
      {busy && <p role="status" className="text-sm py-2">Syncing personal memory…</p>}
      {prefs && <fieldset disabled={busy} className="min-w-0">
        {options.map(([key, label, description]) => (
          <SettingRow key={key} label={label} description={description}>
            <Switch label={label} checked={prefs[key]} disabled={busy}
              onChange={() => change('/settings', 'PATCH', { [key]: !prefs[key] })} />
          </SettingRow>
        ))}
        <form className="flex gap-2 mt-5" onSubmit={e => {
          e.preventDefault();
          if (draft.trim()) change('', 'POST', { text: draft.trim() });
        }}>
          <input aria-label="New private memory" className="tn-input flex-1 min-w-0" maxLength={4000}
            placeholder="Add a private memory" value={draft} onChange={e => setDraft(e.target.value)} />
          <button className={button + ' tn-btn-primary'} disabled={!draft.trim()}>Save</button>
        </form>
        <form className="flex gap-2 mt-3 flex-wrap" onSubmit={e => { e.preventDefault(); void load(0, query.trim()); }}>
          <input type="search" className="tn-input flex-1 min-w-0" aria-label="Search confirmed memories"
            placeholder="Search confirmed memories" value={query} onChange={e => setQuery(e.target.value)} />
          <button className={button}>Search</button>
          <button type="button" className={button} onClick={() => { setQuery(''); void load(); }}>Show all</button>
        </form>
        {page && !page.records.length && <p className="text-sm py-4">{page.clarification || 'No memories to show.'}</p>}
        <ul>{page?.records.map(entry => <MemoryEntry key={entry.id + ':' + version.current} entry={entry} change={change} />)}</ul>
        <div className="flex gap-2 mt-2">
          {offset > 0 && <button className={button} onClick={() => void load(offset-25)}>Previous</button>}
          {page?.more && <button className={button} onClick={() => void load(offset+25)}>Next</button>}
        </div>
      </fieldset>}
    </section>
  );
}
