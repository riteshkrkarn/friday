// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../lib/api';
import { ChatSkillPreview } from '../components/SkillReview';
import { SkillsPage } from './SkillsPage';

vi.mock('../lib/api', () => ({ apiFetch: vi.fn() }));

const token = 'x'.repeat(32);
const commit = 'a'.repeat(40);
const item = {
  id: 'a1', name: 'Film guide', kind: 'playbook', cue: 'Fix grainy negatives',
  link: 'https://github.com/example/film', description: 'Darkroom tips',
  content: '<img src="https://example.invalid">', path: 'SKILL.md',
  credentials: ['DEMO_KEY'], permissions: ['Chat'], dependencies: [], requested: ['Shell'],
};
const preview = { preview_id: token, repo: 'example/film', commit, notices: [], items: [item] };
const fetch = vi.mocked(apiFetch);
const respond = (value: unknown, status = 200) =>
  fetch.mockResolvedValueOnce(new Response(JSON.stringify(value), { status }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

async function mount(node: React.ReactNode) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(node));
  return {
    container,
    click: (label: string) => act(async () => {
      const button = [...container.querySelectorAll('button')].find(b => b.textContent?.includes(label));
      expect(button).toBeDefined();
      button!.click();
    }),
    cleanup: async () => {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

it('opens a pinned Chat review with inert text and requires individual approval', async () => {
  respond(preview);
  const { container, click, cleanup } = await mount(<ChatSkillPreview token={token} />);
  try {
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][0]).toBe('/v1/skills/previews/' + token);
    expect(container.textContent).toContain('DEMO_KEY');
    expect(container.textContent).toContain('Shell');
    expect(container.querySelector('img')).toBeNull();
    respond({ status: 'enabled' });
    await click('Approve, test');
    expect(JSON.parse(fetch.mock.calls[1][1]?.body as string)).toEqual({
      preview_id: token, id: item.id, commit, approved: true, cue: item.cue,
    });
    expect(container.textContent).toContain('Local check passed');
  } finally { await cleanup(); }
});

it('displays expired reviews without silently downloading a new version', async () => {
  respond({ detail: 'Expired review' }, 400);
  const { container, cleanup } = await mount(<ChatSkillPreview token={token} />);
  try {
    expect(container.textContent).toContain('Expired review');
    expect(fetch).toHaveBeenCalledTimes(1);
  } finally { await cleanup(); }
});

it('shows the update diff and confirms removal before deleting', async () => {
  const installed = { ...item, commit, url: item.link, enabled: true, ready: true };
  respond({ available: true, skills: [installed] });
  const { container, click, cleanup } = await mount(<SkillsPage />);
  try {
    respond({ ...preview, commit: 'b'.repeat(40), items: [{ ...item, installed: commit, diff: '+New text' }] });
    await click('Review update');
    expect(container.textContent).toContain('+New text');
    await click('Remove');
    expect(fetch).toHaveBeenCalledTimes(2);
    respond({ status: 'ok' });
    respond({ available: true, skills: [] });
    await click('Confirm removal');
    expect(fetch.mock.calls[2][0]).toBe('/v1/skills/a1?commit=' + commit);
    expect(fetch.mock.calls[2][1]?.method).toBe('DELETE');
    expect(container.textContent).not.toContain('Film guide');
  } finally { await cleanup(); }
});
