import { useCallback, useEffect, useRef, useState } from 'react';
import { GitBranch, ArrowUpRight } from 'lucide-react';
import { PageHeader, SectionHeading } from '../components/transit';
import { SkillReview, skillsRequest, type Preview } from '../components/SkillReview';
import { SkillConnections, type Connection } from '../components/SkillConnections';

type Installed = {
  id: string; repo: string; url: string; name: string; link: string; cue: string;
  commit: string; previous?: string; enabled: boolean; ready: boolean;
};
type Library = { available: boolean; skills: Installed[]; integrations?: Connection[] };

export function SkillsPage() {
  const [library, setLibrary] = useState<Library>();
  const [url, setUrl] = useState('');
  const [review, setReview] = useState<Preview>();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [confirm, setConfirm] = useState('');
  const top = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    try {
      setLibrary(await skillsRequest<Library>());
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  const installed = library?.skills.filter(item => item.id) ?? [];

  async function perform(action: string, item?: Installed) {
    setBusy(action);
    setError('');
    setNotice('');
    setConfirm('');
    try {
      if (action === 'preview') {
        const source = item?.url ?? url.trim();
        setUrl(source);
        setReview(undefined);
        top.current?.scrollTo?.({ top: 0 });
        const data = await skillsRequest<Preview>('/preview', { url: source });
        if (item) {
          const target = data.items.find(row => row.id === item.id);
          if (!target) throw new Error('This skill is missing at the new revision. Your installed copy is unchanged.');
          data.items = [target];
        }
        setReview(data);
      } else if (item) {
        const path = '/' + item.id + (action === 'remove' ? '' : '/' + action) + '?commit=' + item.commit;
        await skillsRequest(path, undefined, action === 'remove' ? 'DELETE' : 'POST');
        if (action === 'test') setNotice(item.name + ' passed its local check.');
        else setReview(undefined);
        await refresh();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy('');
    }
  }

  return (
    <div className="min-w-0 flex-1 overflow-y-auto" ref={top}>
      <div className="tn-page">
        <div className="tn-page-inner" data-measure="form">
          <PageHeader title="Skills" description="Give Friday a method to follow. Once enabled, a skill is available whenever you ask a related question in Chat." />
          <SectionHeading as="h2">Add from GitHub</SectionHeading>
          <form className="mt-4 flex flex-wrap items-center gap-2"
            onSubmit={event => { event.preventDefault(); void perform('preview'); }}>
            <label className="relative min-w-0 flex-[1_1_16rem]">
              <GitBranch size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--color-text-secondary)]" />
              <input className="tn-input w-full" style={{ paddingLeft: 36 }} type="url" required
                placeholder="https://github.com/owner/repo" value={url} disabled={!!busy}
                aria-label="Public GitHub repository URL" onChange={e => setUrl(e.target.value)} />
            </label>
            <button className="tn-btn tn-btn-primary" disabled={!url.trim() || !!busy || !library?.available}>
              {busy === 'preview' ? 'Inspecting…' : 'Preview skills'}
            </button>
          </form>
          <p className="mt-2 text-[13px] text-[var(--color-text-secondary)]">
            {library && !library.available ? 'Enable skills and the native Friday Chat agent first.'
              : 'Paste a public repository or folder here or directly in Chat. You approve each installation.'}
          </p>
          {review && <SkillReview key={review.preview_id} preview={review} onInstall={refresh} />}
          <SkillConnections items={library?.integrations ?? []} refresh={refresh} />
          <SectionHeading as="h2" className="mt-10">Installed from GitHub</SectionHeading>
          {error && <p className="my-3 text-sm" role="alert">{error}</p>}
          {notice && <p className="my-3 text-sm" role="status">{notice}</p>}
          {!installed.length && !error && (
            <p className="py-5 text-sm text-[var(--color-text-secondary)]">
              {library ? 'Your installed skills will appear here.' : 'Loading skills…'}
            </p>
          )}
          {installed.map(item => (
            <article key={item.id} className="border-b border-[var(--color-border)] py-5 text-[13px] leading-5 [overflow-wrap:anywhere]">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="text-base font-semibold">{item.name}</h3>
                <span className="tn-mono text-xs">{item.ready ? 'Ready in Chat' : item.enabled ? 'Setup needed' : 'Disabled'}</span>
              </div>
              <p className="my-1">{item.cue}</p>
              <a className="tn-link inline-flex items-center gap-1" href={item.link} target="_blank" rel="noopener noreferrer">
                {item.repo} · {item.commit.slice(0, 8)} <ArrowUpRight size={14} />
              </a>
              <div className="mt-3 flex flex-wrap gap-2">
                {[
                  ['test', 'Test'], [item.enabled ? 'disable' : 'enable', item.enabled ? 'Disable' : 'Enable'],
                  ['preview', 'Review update'], ...(item.previous ? [['rollback', 'Roll back to ' + item.previous.slice(0, 8)]] : []),
                  ['remove', 'Remove'],
                ].map(([action, label]) => (
                  <button key={action} disabled={!!busy} className="tn-btn tn-btn-sm tn-btn-ghost"
                    onClick={() => action === 'remove' ? setConfirm(item.id) : void perform(action, item)}>{label}</button>
                ))}
              </div>
              {confirm === item.id && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <span>Remove this skill and its saved versions?</span>
                  <button className="tn-btn tn-btn-sm tn-btn-primary" onClick={() => void perform('remove', item)}>Confirm removal</button>
                  <button className="tn-btn tn-btn-sm" onClick={() => setConfirm('')}>Cancel</button>
                </div>
              )}
            </article>
          ))}
        </div>
      </div>
    </div>
  );
}
