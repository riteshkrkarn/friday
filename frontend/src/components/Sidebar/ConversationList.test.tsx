// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useAppStore } from '../../lib/store';
import { ConversationList } from './ConversationList';

let container: HTMLDivElement;
let root: Root;
const select = vi.fn();

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  select.mockReset();
  container = document.createElement('div');
  document.body.append(container);
  root = createRoot(container);
  useAppStore.setState({
    conversations: [
      { id: 'a', title: 'New notes', updatedAt: 9, createdAt: 1, model: 'demo', messages: [] },
      { id: 'b', title: 'Demo', pinnedAt: 4, updatedAt: 3, createdAt: 1, model: 'demo', projectId: 'app',
        messages: [{ id: 'm', role: 'user', timestamp: 1, content: 'Review the lighthouse findings' }] },
      { id: 'c', title: 'Roadmap', pinnedAt: 7, updatedAt: 2, createdAt: 1, model: 'demo', messages: [] },
    ],
  });
});

afterEach(async () => {
  await act(async () => { root.unmount(); });
  container.remove();
  vi.unstubAllGlobals();
});

async function render(searchQuery = '', projectId?: string) {
  await act(async () => {
    root.render(<ConversationList projectId={projectId} searchQuery={searchQuery}
      onSelect={select} onAction={vi.fn()} onPin={vi.fn()} />);
  });
}

const titles = () => Array.from(container.querySelectorAll('.tn-convo-title'), el => el.textContent);

it('places pins above recent chats without duplicates and lets people collapse them', async () => {
  await render();
  expect(titles()).toEqual(['Roadmap', 'Demo', 'New notes']);
  await act(async () => container.querySelector<HTMLButtonElement>('h2 button')!.click());
  expect(titles()).toEqual(['New notes']);
  await render('LIGHTHOUSE');
  expect(titles()).toEqual(['Demo']);
  await act(async () => container.querySelector<HTMLButtonElement>('.tn-convo-title')!.click());
  expect(select).toHaveBeenCalledWith('b');
});

it('scopes search results and pinned chats to the open folder', async () => {
  await render('', 'app');
  expect(titles()).toEqual(['Demo']);
  await render('roadmap', 'app');
  expect(titles()).toEqual([]);
  expect(container.textContent).toContain('No matching chats');
});
