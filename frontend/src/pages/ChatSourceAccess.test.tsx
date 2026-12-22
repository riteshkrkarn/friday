// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { chatAccess, type ChatAccess } from '../lib/connectors-api';
import { ChatSourceAccess } from './ChatSourceAccess';

vi.mock('../lib/connectors-api', () => ({ chatAccess: vi.fn() }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

it.each(['gmail', 'notion'] as const)('selects %s content, opts into sharing independently and revokes', async source => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const account = source === 'gmail' ? 'test@example.org' : 'Study workspace';
  const name = source === 'gmail' ? 'Travel' : 'Project deadlines';
  const data: ChatAccess = {
    link: 'this-account', account, selection: [], cloud: false,
    choices: [{ id: 'chosen', name, kind: source === 'gmail' ? 'label' : 'page' },
      { id: 'other', name: 'Other', kind: 'label' }],
  };
  const access = vi.mocked(chatAccess).mockResolvedValue(data);
  const changed = vi.fn();
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  const render = (count: number) => act(async () => root.render(<ChatSourceAccess
    source={source} disabled={false} onChange={changed}
    status={{ state: 'idle', items_synced: 0, items_total: 0, last_sync: null,
      error: null, account, chat_selected: count }} />));
  const button = (label: string) => Array.from(container.querySelectorAll('button')).find(
    b => b.textContent?.includes(label),
  )!;
  const click = (element: HTMLElement) => act(async () => element.click());
  try {
    await render(0);
    await click(button('Choose'));
    expect(container.textContent).toContain(name);
    const [first, other, sharing] = Array.from(container.querySelectorAll<HTMLInputElement>('input[type=checkbox]'));
    expect(button('Save selection').disabled).toBe(true);
    await click(first);
    expect(other.checked).toBe(false);
    expect(sharing.checked).toBe(false);
    await click(button('Save selection'));
    expect(access).toHaveBeenLastCalledWith(source, { link: data.link, selection: ['chosen'], cloud: false });
    await render(1);
    access.mockResolvedValue({ ...data, selection: ['chosen'] });
    await click(button('Edit Chat access'));
    await click(container.querySelectorAll<HTMLInputElement>('input[type=checkbox]')[2]);
    await click(button('Save selection'));
    expect(access).toHaveBeenLastCalledWith(source, { link: data.link, selection: ['chosen'], cloud: true });
    await click(button('Turn off'));
    expect(access).toHaveBeenLastCalledWith(source, null);
    expect(changed).toHaveBeenCalledTimes(3);
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});
