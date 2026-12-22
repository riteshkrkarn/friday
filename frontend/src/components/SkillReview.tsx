import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { Check, ChevronRight, GitCommitHorizontal } from 'lucide-react';
import { apiFetch } from '../lib/api';

type Candidate = {
  id: string;
  name: string;
  path: string;
  description: string;
  link: string;
  license: string;
  kind: 'reference' | 'instructions' | 'pipeline' | 'playbook' | 'unsupported';
  requested: string[];
  permissions: string[];
  dependencies: string[];
  credentials: string[];
  problem: string;
  content: string;
  cue: string;
  installed?: string;
  diff?: string;
};

export type Preview = {
  integrations?: string[];
  execution_status?: 'setup_required' | 'ready' | 'adapter_needed' | 'unsupported';
  preview_id: string;
  repo: string;
  description: string;
  commit: string;
  license: string;
  notices: string[];
  items: Candidate[];
};

export async function skillsRequest<T>(path = '', body?: object, method = body ? 'POST' : 'GET'): Promise<T> {
  const response = await apiFetch('/v1/skills' + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'Could not reach Friday’s skills service.');
  }
  return data;
}

const kindLabel = {
  reference: 'README reference', instructions: 'Instruction guide', pipeline: 'Calculator',
  playbook: 'Playbook', unsupported: 'Unavailable',
};

function DocumentText({ title, text }: { title: string; text: string }) {
  return (
    <details className="my-2">
      <summary className="cursor-pointer tn-link">{title}</summary>
      <pre dir="auto" className="tn-mono mt-2 max-h-72 overflow-auto whitespace-pre-wrap p-3 text-xs leading-5"
        style={{ background: 'var(--color-bg-tertiary)' }}>{text}</pre>
    </details>
  );
}

function Choice({ item, preview, onInstall }: {
  item: Candidate; preview: Preview; onInstall?: () => void;
}) {
  const [cue, setCue] = useState(item.cue);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const current = item.installed === preview.commit;
  const install = async () => {
    setBusy(true);
    setError('');
    try {
      await skillsRequest('', {
        preview_id: preview.preview_id, id: item.id, commit: preview.commit,
        cue: cue.trim(), approved: true,
      });
      setDone(true);
      onInstall?.();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="group/skill border-t border-[var(--color-border)]" open={preview.items.length === 1}>
      <summary className="flex cursor-pointer list-none items-start gap-2 py-3">
        <ChevronRight size={16} className="mt-0.5 shrink-0 group-open/skill:rotate-90" aria-hidden />
        <span className="flex flex-1 flex-col gap-1">
          <span className="flex flex-wrap items-baseline justify-between gap-1">
            <strong className="text-sm">{item.name}</strong>
            <span className="tn-mono text-xs text-[var(--color-text-secondary)]">
              {done ? 'Enabled' : current ? 'Installed' : item.installed ? 'Update' : kindLabel[item.kind]}
            </span>
          </span>
          <span className="text-[var(--color-text-secondary)]">{item.description || item.path}</span>
        </span>
      </summary>
      <div className="pb-5 pl-6">
        <a className="tn-link tn-mono text-xs" href={item.link} target="_blank" rel="noopener noreferrer">{item.path} ↗</a>
        <dl className="my-3 grid grid-cols-[minmax(90px,28%)_minmax(0,1fr)] gap-x-3 gap-y-1">
          <dt>License</dt><dd>{item.license}</dd>
          <dt>Dependencies</dt><dd>{item.dependencies.join(' · ') || 'None declared'}</dd>
          <dt>Credentials</dt><dd>{item.credentials.join(', ') || 'None detected'}</dd>
          <dt>Requested tools</dt><dd>{item.requested.join(', ') || 'None declared'}</dd>
          <dt>Friday allows</dt><dd>{item.permissions.join(', ') || 'No access'}</dd>
        </dl>
        {item.diff && <DocumentText title={'Changes since ' + item.installed?.slice(0, 8)} text={item.diff} />}
        <DocumentText title="Read full document" text={item.content} />
        {item.problem ? <p role="alert">{item.problem}</p> : done ? (
          <p role="status" className="flex items-center gap-2 font-medium">
            <Check size={15} /> Local check passed. Ask a related question in Chat.
          </p>
        ) : current ? <p>You already have this version. Manage it in Skills.</p> : (
          <>
            <label className="mt-4 block font-medium">
              When should Friday use this?
              <textarea rows={2} maxLength={240} value={cue} disabled={busy}
                className="tn-input mt-1 block w-full resize-y font-normal"
                onChange={e => setCue(e.target.value.replace(/[\r\n]+/g, ' '))} />
            </label>
            <p className="mb-3 text-xs leading-5 text-[var(--color-text-secondary)]">
              Check this description before approving. Friday shares it with the Chat model to select skills.
            </p>
            <button className="tn-btn tn-btn-primary tn-btn-sm" disabled={busy || !cue.trim()} onClick={install}>
              {busy ? 'Checking…' : item.installed ? 'Approve update and enable' : 'Approve, test and enable'}
            </button>
          </>
        )}
        {error && <p role="alert" className="mt-2">{error}</p>}
      </div>
    </details>
  );
}

export function SkillReview({ preview, onInstall }: { preview: Preview; onInstall?: () => void }) {
  const [search, setSearch] = useState('');
  const filtered = preview.items.filter(item =>
    [item.name, item.description, item.path].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
  return (
    <section aria-label="Review GitHub skills"
      className="mt-4 min-w-0 border-l-4 border-[var(--line-tools)] pl-4 text-[13px] leading-5 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <strong className="text-base">{preview.repo}</strong>
        <span className="tn-mono inline-flex items-center gap-1 text-xs" title={preview.commit}>
          <GitCommitHorizontal size={16} />{preview.commit.slice(0, 8)} · {preview.license}
        </span>
      </div>
      {onInstall && preview.description && <p className="mt-1">{preview.description}</p>}
      {preview.integrations?.length ? (
        <p className="mt-2"><Link className="tn-link" to={'/skills#connect-' + preview.integrations[0]}>
          {preview.execution_status === 'ready' ? 'Manage tool access in Skills' : 'Set up tools in Skills'}
        </Link> · Tool access is separate from guide approval.</p>
      ) : preview.execution_status && (
        <p className="mt-2">{preview.execution_status === 'unsupported'
          ? 'This repository has no supported tool interface.'
          : 'Running this project needs a reviewed adapter. You can still use supported guides below.'}</p>
      )}
      <p className="my-3 text-[var(--color-text-secondary)]">
        Review each document before enabling it. Guides can shape answers. Friday skips repository
        scripts, packages and account connections. Some requirements may be missing.
      </p>
      {preview.notices.map(note => <p className="mb-2 font-medium" key={note}>{note}</p>)}
      {preview.items.length > 5 && (
        <input type="search" aria-label="Filter skills" placeholder={'Filter ' + preview.items.length + ' skills'}
          className="tn-input mb-3 w-full" value={search} onChange={e => setSearch(e.target.value)} />
      )}
      {!!search && !filtered.length && <p>No matching skills.</p>}
      {preview.items.map(item => (
        <div key={item.id} hidden={!filtered.includes(item)}>
          <Choice preview={preview} item={item} onInstall={onInstall} />
        </div>
      ))}
    </section>
  );
}

export function ChatSkillPreview({ token }: { token: string }) {
  const [review, setReview] = useState<Preview>();
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    if (!/^[\w-]{32}$/.test(token)) {
      setError('Invalid review. Paste the GitHub link again.');
      return;
    }
    skillsRequest<Preview>('/previews/' + token)
      .then(data => { if (active) setReview(data); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [token]);
  if (error) return <p role="alert" className="mt-2 text-sm">{error}</p>;
  return review ? <SkillReview preview={review} /> : <p role="status">Loading review…</p>;
}
