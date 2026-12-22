import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Download } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { skillsRequest } from './SkillReview';
import { SectionHeading, Station } from './transit';

export type Connection = {
  id: string; repo: string; title: string; purpose: string; grants: string[];
  status: 'ready' | 'setup_required'; image?: string;
};

type StudySession = { title: string; kind: string; pending: string; updated_at: string };

export function parseStudyFile(text: string): StudySession[] {
  const data = JSON.parse(text);
  if (data?.format !== 'friday-study-v1' || !Array.isArray(data.sessions) ||
    !data.sessions.length || data.sessions.length > 30 ||
    data.sessions.some((s: StudySession) => !s || typeof s.title !== 'string' ||
      !['teaching', 'practice'].includes(s.kind) || !['exercise', 'question', 'none'].includes(s.pending) ||
      typeof s.updated_at !== 'string')) throw new Error('Invalid export');
  return data.sessions.map(({ title, kind, pending, updated_at }: StudySession) => ({ title, kind, pending, updated_at }));
}

function AccessRow({ item, refresh }: { item: Connection; refresh: () => Promise<void> }) {
  const [folder, setFolder] = useState('');
  const [sessions, setSessions] = useState<StudySession[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [consent, setConsent] = useState(false);
  const selection = useRef(0);
  const row = useRef<HTMLDetailsElement>(null);
  const hash = window.location.hash;
  useEffect(() => {
    if (row.current && hash === '#connect-' + item.id) {
      row.current.open = true;
      row.current.scrollIntoView?.({ block: 'nearest' });
    }
  }, [item.id, hash]);
  const ready = item.status === 'ready';
  const learn = item.id === 'study_next';
  const sellbird = item.id === 'outreach_reviews';
  const enabled = ready || (consent && (!learn || !!sessions.length) && (!sellbird || !!folder.trim()));

  async function change() {
    setBusy(true);
    setError('');
    try {
      await skillsRequest('/integrations/' + item.id, ready
        ? { approved: false, grants: [] }
        : { approved: true, grants: item.grants, folder: folder.trim(), sessions });
      setConsent(false);
      setFolder('');
      setSessions([]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      await refresh();
      setBusy(false);
    }
  }

  async function download() {
    try {
      const response = await apiFetch('/v1/skills/companion/learnharness');
      if (!response.ok) throw new Error();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(await response.blob());
      a.download = 'friday-export.zip';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch { setError('Could not download the companion. Check the Friday server.'); }
  }

  async function choose(file?: File) {
    const request = ++selection.current;
    setConsent(false);
    setSessions([]);
    setError('');
    if (!file) return;
    try {
      if (file.size > 65536) throw new Error();
      const data = parseStudyFile(await file.text());
      if (request === selection.current) setSessions(data);
    } catch {
      if (request === selection.current) setError('Choose a Friday study export with 1 to 30 sessions.');
    }
  }

  return (
    <details ref={row} id={'connect-' + item.id} className="group/tool border-b border-[var(--color-border)] text-[13px] leading-5">
      <summary className="flex cursor-pointer list-none items-center gap-3 py-4">
        <Station line="tools" state={ready ? 'current' : 'open'} />
        <strong className="min-w-0 flex-1 text-sm">{item.title}</strong>
        <span className="tn-mono text-xs text-[var(--color-text-secondary)]">{ready ? 'Ready in Chat' : 'Set up'}</span>
        <ChevronDown className="shrink-0 group-open/tool:rotate-180" size={15} aria-hidden />
      </summary>
      <div className="flex flex-col items-start gap-3 pb-5 pl-[26px] [overflow-wrap:anywhere]">
        <p>{item.purpose}</p>
        {ready && item.image && <span className="tn-mono text-xs" title={item.image}>Verified image · {item.image.slice(7, 19)}</span>}
        {!ready && learn && (
          <>
            <button className="tn-btn tn-btn-sm" onClick={download}><Download size={14} /> Download companion</button>
            <p>Extract the ZIP into the plugins folder in your LearnHarness data directory. Enable Friday study export in LearnHarness, choose sessions and download the summary file.</p>
            <label>Open the exported summary file
              <input className="mt-1 block max-w-full" type="file" accept=".json" disabled={busy}
                onChange={e => void choose(e.target.files?.[0])} />
            </label>
            {!!sessions.length && <div className="max-h-40 w-full overflow-auto">
              {sessions.map((s, i) => <p key={i}>{s.title} · {s.updated_at.slice(0, 10)} · {s.kind}
                {s.pending !== 'none' && ' · open ' + s.pending}</p>)}
            </div>}
          </>
        )}
        {!ready && !learn && (
          <div className="w-full">
            <p>Start Docker with Linux containers. From Friday’s project folder, build the reviewed runtime once.</p>
            <code className="tn-mono mt-1 block select-all bg-[var(--color-bg-tertiary)] p-2 text-xs">docker build -t friday-skills:v1 deploy/skill-runtime</code>
          </div>
        )}
        {!ready && sellbird && (
          <label className="w-full">Local Sellbird data folder
            <input className="tn-input mt-1 w-full" value={folder} disabled={busy}
              onChange={e => { setFolder(e.target.value); setConsent(false); }} />
            <span className="mt-1 block text-[var(--color-text-secondary)]">
              Start the dashboard first. Friday uses its agent token locally and sends only queue counts to the offline container.
            </span>
          </label>
        )}
        <p><strong>Access</strong> · {item.grants.join(' · ')}</p>
        {!ready && (
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={consent} disabled={busy}
              onChange={e => setConsent(e.target.checked)} />
            Allow this read for this server session
          </label>
        )}
        <button className={'tn-btn tn-btn-sm ' + (ready ? 'tn-btn-ghost' : 'tn-btn-primary')}
          disabled={busy || !enabled} onClick={change}>
          {busy ? (ready ? 'Disconnecting…' : 'Testing…') : ready ? 'Disconnect' : 'Test and enable'}
        </button>
        {error && <p role="alert">{error}</p>}
      </div>
    </details>
  );
}

export function SkillConnections({ items, refresh }: { items: Connection[]; refresh: () => Promise<void> }) {
  if (!items.length) return null;
  return (
    <section className="mt-8">
      <SectionHeading as="h2">Tools in Chat</SectionHeading>
      <p className="mt-3 text-[13px] leading-5 text-[var(--color-text-secondary)]">
        Choose individual reads. Disconnect at any time. Access ends when Friday’s server restarts.
      </p>
      {items.map(item => <AccessRow key={item.id} item={item} refresh={refresh} />)}
    </section>
  );
}
