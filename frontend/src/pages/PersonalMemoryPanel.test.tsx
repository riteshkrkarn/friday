// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../lib/api';
import { PersonalMemoryPanel } from './PersonalMemoryPanel';

vi.mock('../lib/api', () => ({ apiFetch: vi.fn() }));
const fetchMock = vi.mocked(apiFetch);
const key = '/v1/personal-memory';
let root: Root;
let node: HTMLDivElement;
const data = {
  settings: { capture: false, cloud: false, recall: false, embeddings: false },
  records: [{ id: 'one', kind: 'preference', text: 'Read books', sources: [{source: 'manual'}],
    confirmed: true, shared: false, occurred: 10, learned: 12, entities: [] }],
};

async function click(label: string) {
  const button = Array.from(node.querySelectorAll('button')).find(
    b => (b.getAttribute('aria-label') || b.textContent) === label,
  );
  expect(button).toBeDefined();
  await act(async () => { button!.click(); });
}

beforeEach(async () => {
  fetchMock.mockReset().mockResolvedValueOnce(Response.json(data));
  node = document.createElement('div');
  root = createRoot(node);
  await act(async () => { root.render(<PersonalMemoryPanel />); });
});

afterEach(async () => { await act(async () => { root.unmount(); }); });

it('refreshes settings from the server after changing consent', async () => {
  const saved = { ...data.settings, capture: true };
  fetchMock.mockResolvedValueOnce(Response.json(saved)).mockResolvedValueOnce(Response.json({ ...data, settings: saved }));
  await click('Capture memories');
  expect(fetchMock).toHaveBeenCalledWith(key + '/settings',
    expect.objectContaining({ method: 'PATCH', body: '{"capture":true}' }));
  expect(node.querySelector('[aria-label="Capture memories"]')?.getAttribute('aria-checked')).toBe('true');
});

it('shows sources and requires confirmation to forget', async () => {
  expect(node.textContent).toContain('manual');
  await click('Forget');
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(node.textContent).toContain('Original chats');
  fetchMock.mockResolvedValueOnce(Response.json({ forgotten: true }))
    .mockResolvedValueOnce(Response.json({ ...data, records: [] }));
  await click('Forget all versions');
  expect(fetchMock).toHaveBeenCalledWith(key + '/one', expect.objectContaining({method: 'DELETE'}));
  expect(node.textContent).not.toContain('Read books');
});

it('does not display a failed change as saved', async () => {
  fetchMock.mockResolvedValueOnce(Response.json({ detail: 'Server denied sharing' }, { status: 422 }));
  await click('Allow sharing');
  expect(node.textContent).toContain('Server denied sharing');
  expect(node.textContent).toContain('Private');
});
