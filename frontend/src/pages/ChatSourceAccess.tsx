import { useState } from 'react';
import { chatAccess, gmailDraftAccess, startServerOAuth, type ChatAccess, type ChatSource } from '../lib/connectors-api';
import type { SyncStatus } from '../types/connectors';

interface Props {
  source: ChatSource;
  status?: SyncStatus;
  disabled: boolean;
  onChange: () => void;
}

export function ChatSourceAccess({ source, status, disabled, onChange }: Props) {
  const [draft, setDraft] = useState<ChatAccess | null>(null);
  const [filter, setFilter] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const unit = source === 'gmail' ? 'labels' : 'pages';
  const selected = status?.chat_selected ?? 0;

  const changeDraftAccess = async () => {
    setError('');
    setNotice('');
    setBusy(true);
    try {
      if (status?.draft_access) await gmailDraftAccess(true);
      else await startServerOAuth('gmail', undefined, true);
      setNotice(status?.draft_access ? 'Draft saving is off.' : 'You can now approve Gmail drafts in Chat.');
      onChange();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not change Gmail draft access.');
    } finally {
      setBusy(false);
    }
  };

  const update = async (action: 'open' | 'save' | 'off') => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      if (action === 'open') {
        const fresh = await chatAccess(source);
        const available = new Set(fresh.choices.map(item => item.id));
        setDraft({ ...fresh, selection: fresh.selection.filter(id => available.has(id)) });
        setFilter('');
      } else {
        if (action === 'save' && draft) {
          const { link, selection, cloud } = draft;
          await chatAccess(source, { link, selection, cloud });
          setNotice('Chat access saved.');
        } else if (action === 'off') {
          await chatAccess(source, null);
          setNotice('Chat access is off. The local search index was removed.');
        }
        setDraft(null);
        onChange();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Check your connection and try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 text-[13px] leading-5" style={{ color: 'var(--color-text-secondary)' }}>
      {status?.account && <div className="break-all">{status.account}</div>}
      {status?.chat_enabled === false && (
        <p>To use this source in Chat, enable <code>server.connected_sources</code> with the native agent and restart Friday.</p>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
        <span>{selected ? `${selected} selected · ${status?.chat_cloud ? 'Model summaries allowed' : 'Local excerpts only'}` : 'Chat access off'}</span>
        <button type="button" className="tn-btn tn-btn-sm" disabled={busy || disabled}
          aria-expanded={!!draft} onClick={() => draft ? setDraft(null) : void update('open')}>
          {busy ? 'Working…' : draft ? 'Cancel' : selected ? 'Edit Chat access' : `Choose ${unit}`}
        </button>
        {!!selected && (
          <button type="button" disabled={disabled || busy} className="tn-btn tn-btn-sm tn-btn-ghost"
            onClick={() => void update('off')}>Turn off Chat access</button>
        )}
      </div>
      {status?.partial && <p>Some pages were unavailable. Check the connection in Notion.</p>}
      {source === 'gmail' && !!selected && status?.chat_enabled && status.last_sync && (
        <div className="mt-3 max-w-xl">
          <strong className="text-[var(--color-text)]">Gmail drafts · {status.draft_access ? 'Enabled' : 'Optional'}</strong>
          <p>Google’s separate permission allows reading, managing drafts and sending mail.
            Friday uses it to verify the original message and save drafts you approve in Chat.
            Friday never sends the reply. Access lasts up to one hour or until the server restarts.</p>
          <button type="button" className="tn-btn tn-btn-sm mt-2" disabled={busy || disabled}
            onClick={() => void changeDraftAccess()}>
            {status.draft_access ? 'Turn off draft saving' : 'Allow draft saving with Google'}
          </button>
        </div>
      )}
      {notice && <p role="status" className="mt-1">{notice}</p>}
      {error && <p role="alert" className="mt-1" style={{ color: 'var(--fail)' }}>{error}</p>}
      {draft && (
        <fieldset disabled={busy || disabled} className="mt-3 max-w-xl min-w-0 pl-4"
          style={{ borderLeft: '3px solid var(--line-data)' }}>
          <legend className="font-semibold" style={{ color: 'var(--color-text)' }}>
            {source === 'gmail' ? 'Labels' : 'Pages and data sources'} · {draft.account}
          </legend>
          <div className="flex items-center gap-3 my-2">
            <input type="search" value={filter} onChange={e => setFilter(e.target.value)}
              placeholder={`Find ${unit}`} aria-label={`Find ${unit}`} className="tn-input min-w-0 flex-1" />
            <span className="tn-mono shrink-0" aria-live="polite">{draft.selection.length} / 20</span>
          </div>
          <div className="max-h-52 overflow-y-auto">
            {draft.choices.filter(c => c.name.toLowerCase().includes(filter.trim().toLowerCase())).map(choice => {
              const checked = draft.selection.includes(choice.id);
              return (
                <label key={choice.id} className="flex gap-2 items-center py-1.5 cursor-pointer">
                  <input type="checkbox" checked={checked} disabled={!checked && draft.selection.length >= 20}
                    style={{ accentColor: 'var(--action)' }}
                    onChange={() => setDraft({ ...draft, selection: checked
                      ? draft.selection.filter(id => id !== choice.id) : [...draft.selection, choice.id] })} />
                  <span className="break-words min-w-0">{choice.name}</span>
                  {choice.kind === 'data_source' && <span className="tn-mono ml-auto">All rows</span>}
                </label>
              );
            })}
            {!draft.choices.length && <p>Nothing available. Check which {unit} this connection can read.</p>}
            {!!draft.choices.length && !draft.choices.some(c => c.name.toLowerCase().includes(filter.trim().toLowerCase())) &&
              <p>No matches. Try a shorter name.</p>}
          </div>
          <p className="mt-2">{source === 'gmail'
            ? 'Sync up to 100 recent emails per label to this device.'
            : 'Sync selected pages and all rows of selected data sources to this device.'}</p>
          <label className="flex gap-2 mt-3 font-semibold items-start" style={{ color: 'var(--color-text)' }}>
            <input type="checkbox" className="mt-1 shrink-0" style={{ accentColor: 'var(--action)' }}
              checked={draft.cloud} onChange={e => setDraft({ ...draft, cloud: e.target.checked })} />
            Allow the chat model to summarize matching excerpts
          </label>
          <p className="ml-5 mt-1">The model sees your question. Turn this on to also share matching titles, senders, dates and short excerpts with the selected model, which may run in the cloud.</p>
          <button type="button" disabled={!draft.selection.length || status?.state === 'syncing'}
            className="tn-btn tn-btn-primary tn-btn-sm mt-3" onClick={() => void update('save')}>
            {status?.state === 'syncing' ? 'Sync in progress…' : 'Save selection'}
          </button>
        </fieldset>
      )}
    </div>
  );
}
