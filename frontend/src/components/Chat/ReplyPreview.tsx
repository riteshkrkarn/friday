import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { Check, ExternalLink, Mail } from 'lucide-react';
import { apiFetch } from '../../lib/api';

interface Reply {
  account: string;
  recipient: string;
  subject: string;
  thread: string;
  link: string;
  body: string;
}

const statusLabels = {
  pending: 'Review reply',
  checking: 'Checking the original email…',
  saving: 'Saving to Gmail…',
  saved: 'Saved in Gmail Drafts · Unsent',
  unknown: 'Save unconfirmed · Check Gmail Drafts before trying again',
  rejected: 'Gmail declined the draft · Check access in Data Sources',
  local: 'Approved locally · Copy the reply into Gmail',
  discarded: 'Draft discarded',
};

type Review = { status: keyof typeof statusLabels; can_save: boolean; options: Reply[] };

async function request(path: string, init?: RequestInit): Promise<Review> {
  const response = await apiFetch(path, { cache: 'no-store', ...init });
  if (!response.ok) {
    const detail = response.status === 409 ? (await response.json()).detail : '';
    throw new Error(detail || 'Could not verify this reply. Check its status before trying again.');
  }
  return response.json();
}

export function ReplyPreview({ token }: { token: string }) {
  const [view, setView] = useState<Review>();
  const [index, setIndex] = useState(-1);
  const [body, setBody] = useState('');
  // Edits stay in this mounted preview and never become part of Chat history.
  const edits = useRef(new Map<number, string>());
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [reload, setReload] = useState(0);
  const path = '/v1/chat/replies/' + token;

  useEffect(() => {
    let active = true;
    request(path).then(data => {
      if (!active) return;
      setView(data);
      setIndex(data.options.length === 1 ? 0 : -1);
      if (data.status !== 'pending') edits.current.clear();
      setBody(data.options.length === 1 ? edits.current.get(0) ?? data.options[0].body : '');
      setError('');
    }).catch(err => {
      if (active) setError(err.message);
    });
    return () => { active = false; };
  }, [path, reload]);

  const choice = view?.options?.[index];
  const pending = view?.status === 'pending';
  const working = view?.status === 'checking' || view?.status === 'saving';
  const canApprove = !busy && !!choice && !!body.trim();

  async function decide(action: 'save' | 'local' | 'discard') {
    if (busy || (action !== 'discard' && !canApprove)) return;
    setBusy(true);
    setError('');
    try {
      const destination = choice && {
        account: choice.account, recipient: choice.recipient, subject: choice.subject,
        thread: choice.thread, link: choice.link,
      };
      const next = await request(path, action === 'discard' ? { method: 'DELETE' } : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ approved: true, action, index, destination, body }),
      });
      setView(next);
      edits.current.clear();
      setIndex(0);
      setBody(next.options?.[0]?.body ?? '');
    } catch (err) {
      setError(err instanceof TypeError ? 'Connection lost. Check the draft status before retrying.'
        : (err as Error).message);
      setView(undefined);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Email draft" className="mt-4 min-w-0 border-l-[3px] pl-4 text-sm leading-6"
      style={{ borderColor: 'var(--line-data)' }}>
      <h3 className="flex items-center gap-2 font-semibold" role="status">
        {view?.status === 'saved' || view?.status === 'local' ? <Check size={16} /> : <Mail size={16} />}
        {view ? statusLabels[view.status] : error ? 'Reply unavailable' : 'Loading preview…'}
      </h3>
      {pending && view.options.length > 1 && (
        <label className="mt-2 block">Choose the message to reply to
          <select className="tn-select mt-1 w-full" value={index} disabled={busy}
            onChange={event => {
              const i = Number(event.target.value);
              setIndex(i);
              setBody(edits.current.get(i) ?? view.options[i]?.body ?? '');
            }}>
            <option value={-1}>Select a message</option>
            {view.options.map((option, i) =>
              <option key={i} value={i}>{i + 1}. {option.subject} · {option.recipient}</option>)}
          </select>
        </label>
      )}
      {choice && (
        <>
          <dl className="my-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 text-[13px] [overflow-wrap:anywhere]">
            <dt>From</dt><dd>{choice.account}</dd>
            <dt>To</dt><dd>{choice.recipient}</dd>
            <dt>Subject</dt><dd>{choice.subject}</dd>
            <dt>Thread</dt><dd>
              {choice.link.startsWith('https://mail.google.com/mail/?authuser=') &&
                <a className="tn-link inline-flex items-center gap-1" href={choice.link} target="_blank" rel="noreferrer">
                  Open original in Gmail <ExternalLink size={12} />
                </a>}
            </dd>
          </dl>
          {pending ? (
            <textarea aria-label="Reply body" rows={7} maxLength={4000} disabled={busy}
              className="tn-textarea block w-full leading-6" value={body}
              onChange={event => {
                edits.current.set(index, event.target.value);
                setBody(event.target.value);
              }} />
          ) : <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{body}</p>}
        </>
      )}
      {pending && (
        <>
          <p className="mt-2 text-[13px] text-[var(--color-text-secondary)]">
            {view.can_save ? 'Saving creates one unsent draft in this Gmail thread.'
              : <>To save in Gmail, allow draft saving in <Link className="tn-link" to="/data-sources">Data Sources</Link>.</>}
            {' '}This local preview expires after 15 minutes.
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {view.can_save && <button type="button" className="tn-btn tn-btn-sm tn-btn-primary"
              disabled={!canApprove} onClick={() => void decide('save')}>Approve &amp; save in Gmail</button>}
            <button type="button" className="tn-btn tn-btn-sm" disabled={!canApprove}
              onClick={() => void decide('local')}>Approve locally</button>
            <button type="button" className="tn-btn tn-btn-sm tn-btn-ghost" disabled={busy}
              onClick={() => void decide('discard')}>Discard</button>
          </div>
        </>
      )}
      {view?.status === 'local' && <button type="button" className="tn-btn tn-btn-sm mt-2"
        onClick={async () => {
          try { await navigator.clipboard.writeText(body); setCopied(true); }
          catch { setError('Select and copy the text above.'); }
        }}>{copied ? 'Copied' : 'Copy reply'}</button>}
      {error && <p role="alert">{error}</p>}
      {(working || (error && !view)) && <button type="button" className="tn-link"
        onClick={() => setReload(n => n + 1)}>Check status</button>}
    </section>
  );
}
