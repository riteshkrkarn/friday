// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const routing = vi.hoisted(() => ({ navigate: vi.fn(), hash: '' }));
vi.mock('react-router', () => ({ useNavigate: () => routing.navigate, useLocation: () => routing }));
vi.mock('../lib/api', () => ({ apiFetch: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { apiFetch } from '../lib/api';
import { toast } from 'sonner';
import { TodayPage } from './TodayPage';

const fetchMock = vi.mocked(apiFetch);
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status, headers: { 'Content-Type': 'application/json' },
});
const savedItem = {
  id: 'server-1', title: 'Submit demo', item_type: 'task', status: 'open',
  due_date: null, needs_update: false, notes: '', created_at: '2026-12-12T00:00:00Z',
};

let container: HTMLDivElement;
let root: Root;

function mockRequests(items: unknown[] = []) {
  fetchMock.mockImplementation(async (path, init) => {
    if (path.startsWith('/v1/items?')) return json({ items });
    if (path === '/v1/repetitions/assistance') return json(overview());
    if (path === '/v1/repetitions/rules') return json({ rules: [] });
    if (path === '/v1/capture/status') return json({ active: false, reason: 'Disabled' });
    if (path === '/v1/brief') return json({ text: 'All clear' });
    if (path.startsWith('/v1/reminders/notifications')) return json({ notifications: [] });
    throw new Error(`Unexpected request: ${path} ${init?.method ?? 'GET'}`);
  });
}

async function mount() {
  await act(async () => { root.render(<TodayPage />); });
}

async function enterTitle(title: string) {
  const input = container.querySelector<HTMLInputElement>('input[aria-label="Quick capture"]')!;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
  await act(async () => {
    setter.call(input, title);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  return input;
}

async function submit() {
  const form = container.querySelector('form[aria-label="Quick capture"]')!;
  await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  localStorage.clear();
  sessionStorage.clear();
  routing.hash = '';
  routing.navigate.mockReset();
  fetchMock.mockReset();
  vi.mocked(toast.success).mockReset();
  vi.mocked(toast.error).mockReset();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => { root.unmount(); });
  container.remove();
  vi.unstubAllGlobals();
});

describe('Today item persistence', () => {
  it('keeps tracked hackathons in daily work without opening discovery', async () => {
    mockRequests([{ ...savedItem, item_type: 'hackathon', notes: 'https://example.com/event' }]);
    await mount();
    expect(container.textContent).toContain('Submit demo');
    expect(container.querySelector('a[href="https://example.com/event"]')).toBeTruthy();
    expect(container.textContent).not.toContain('Discover hackathons');
    expect(fetchMock.mock.calls.some(([path]) => path.startsWith('/v1/hackathons'))).toBe(false);
  });

  it('focuses the capture field when opened through Quick Capture', async () => {
    routing.hash = '#capture';
    mockRequests();
    await mount();
    expect(document.activeElement).toBe(container.querySelector('input[aria-label="Quick capture"]'));
  });

  it('focuses a linked item and returns to Chat with a draft request only', async () => {
    routing.hash = '#item-a12345678901';
    mockRequests([{ ...savedItem, id: 'a12345678901' }]);
    await mount();
    expect(document.activeElement?.id).toBe('item-a12345678901');
    const discuss = Array.from(container.querySelectorAll('button'))
      .find(button => button.textContent?.includes('Discuss in Chat'));
    await act(async () => { discuss!.click(); });
    expect(routing.navigate).toHaveBeenCalledWith('/chat', { state: { discussToday: true } });
    expect(fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true);
  });

  it('reports a stale item link without choosing another task', async () => {
    routing.hash = '#item-111111111111';
    mockRequests([savedItem]);
    await mount();
    expect(toast.error).toHaveBeenCalledWith('This item is no longer in the Today list.');
  });

  it('keeps in-progress deadlines actionable and archived work out of Today', async () => {
    const live = { ...savedItem, status: 'in_progress', due_date: '2020-01-01' };
    mockRequests([live, { ...live, id: 'old', status: 'archived', title: 'Archived exam' }]);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => init?.method === 'PATCH'
      ? Promise.resolve(json({ ...live, status: 'done' })) : base(path, init));
    await mount();
    expect(fetchMock.mock.calls.some(([url]) => url.includes('today_view=true'))).toBe(true);
    expect(container.textContent).not.toContain('Archived exam');
    expect(container.textContent).toContain('in progress');
    expect(container.textContent).toContain('1 dated deadline, 1 open item');
    await act(async () => {
      container.querySelector<HTMLButtonElement>('button[aria-label="Mark Submit demo done"]')!.click();
    });
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH');
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ status: 'done' });
    expect(container.textContent).toContain('0 dated deadlines, 0 open items');
  });

  it('retries the same revision and refreshes after a concurrent chat change', async () => {
    const project = { ...savedItem, item_type: 'project', updated_at: 'version-1' };
    const attempted: RequestInit[] = [];
    mockRequests([project]);
    const base = fetchMock.getMockImplementation()!;
    const keys: string[] = [];
    fetchMock.mockImplementation((path, init) => {
      if (init?.method === 'PATCH') {
        const headers = new Headers(init.headers);
        keys.push(headers.get('Idempotency-Key')!);
        attempted.push(init);
        if (keys.length === 1) return Promise.reject(new Error('lost response'));
        return Promise.resolve(json({}, 409));
      }
      if (keys.length === 2 && path.startsWith('/v1/items?')) {
        return Promise.resolve(json({ items: [{ ...project, title: 'Changed by chat' }] }));
      }
      return base(path, init);
    });
    await mount();
    const button = container.querySelector<HTMLButtonElement>('button[aria-label="Mark Submit demo done"]')!;
    for (let i = 0; i < 2; i++) await act(async () => { button.click(); });
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toEqual(keys[0]);
    expect(new Headers(attempted[0].headers).get('If-Match')).toBe('"version-1"');
    expect(JSON.parse(String(attempted[0].body))).toEqual({ status: 'done', needs_update: true });
    expect(container.textContent).toContain('Changed by chat');
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('keeps an item when the deletion receipt names a different record', async () => {
    mockRequests([savedItem]);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => init?.method === 'DELETE'
      ? Promise.resolve(json({ deleted: 'wrong' })) : base(path, init));
    await mount();
    await act(async () => {
      container.querySelector<HTMLButtonElement>('button[aria-label="Remove Submit demo"]')!.click();
    });
    expect(container.textContent).toContain('Submit demo');
    expect(toast.error).toHaveBeenCalledOnce();
  });
  it('reuses the operation key after a lost response and starts a new one after success', async () => {
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    const keys: string[] = [];
    fetchMock.mockImplementation((path, init) => {
      if (path === '/v1/items' && init?.method === 'POST') {
        keys.push((init.headers as Record<string, string>)['Idempotency-Key']);
        return keys.length === 1
          ? Promise.reject(new Error('connection lost'))
          : Promise.resolve(json(savedItem, 201));
      }
      return base(path, init);
    });
    await mount();
    await enterTitle('Submit demo');
    await submit();
    expect(toast.error).toHaveBeenCalledOnce();
    await submit();
    expect(toast.success).toHaveBeenCalledOnce();
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);

    await enterTitle('Submit demo');
    await submit();
    expect(keys[2]).not.toBe(keys[1]);
  });

  it('does not report a save until the server confirms it', async () => {
    mockRequests();
    let finish!: (response: Response) => void;
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => path === '/v1/items' && init?.method === 'POST'
      ? new Promise<Response>((resolve) => { finish = resolve; })
      : base(path, init));
    await mount();
    const input = await enterTitle('Submit demo');
    await submit();
    expect(toast.success).not.toHaveBeenCalled();
    expect(input.value).toBe('Submit demo');
    expect(container.textContent).not.toContain('Submit demo');
    await act(async () => { finish(json(savedItem, 201)); });
    expect(container.textContent).toContain('Submit demo');
    expect(toast.success).toHaveBeenCalledOnce();
    expect(input.value).toBe('');
  });

  it('keeps the input and reports an error when the server rejects a save', async () => {
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => path === '/v1/items' && init?.method === 'POST'
      ? Promise.resolve(json({ detail: 'failed' }, 500)) : base(path, init));
    await mount();
    const input = await enterTitle('Submit demo');
    await submit();
    expect(input.value).toBe('Submit demo');
    expect(container.textContent).not.toContain('Submit demo');
    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledOnce();
  });

  it('preserves and recovers an item saved only by an older browser version', async () => {
    localStorage.setItem('friday-items-v1', JSON.stringify([{
      id: 'item-123', title: 'Submit demo', type: 'task', status: 'open', createdAt: '2026-12-12',
    }]));
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => path === '/v1/items' && init?.method === 'POST'
      ? Promise.resolve(json(savedItem, 201)) : base(path, init));
    await mount();
    expect(container.textContent).toContain('only saved in this browser');
    const button = [...container.querySelectorAll('button')].find((el) => el.textContent?.includes('Save to Friday'))!;
    await act(async () => { button.click(); });
    expect(container.textContent).not.toContain('only saved in this browser');
    expect(JSON.parse(localStorage.getItem('friday-items-v1')!)[0].id).toBe('server-1');
  });

  it('reuses the legacy recovery key after a lost response and page reload', async () => {
    localStorage.setItem('friday-items-v1', JSON.stringify([{
      id: 'item-123', title: 'Submit demo', type: 'task', status: 'open', createdAt: '2026-12-12',
    }]));
    let serverItems: unknown[] = [];
    const keys: string[] = [];
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => {
      if (path.startsWith('/v1/items?')) return Promise.resolve(json({ items: serverItems }));
      if (path === '/v1/items' && init?.method === 'POST') {
        keys.push((init.headers as Record<string, string>)['Idempotency-Key']);
        serverItems = [savedItem];
        return keys.length === 1 ? Promise.reject(new Error('response lost')) : Promise.resolve(json(savedItem, 201));
      }
      return base(path, init);
    });
    await mount();
    let button = [...container.querySelectorAll('button')].find((el) => el.textContent?.includes('Save to Friday'))!;
    await act(async () => { button.click(); });
    expect(toast.error).toHaveBeenCalledOnce();
    await act(async () => { root.unmount(); });
    root = createRoot(container);
    await mount();
    button = [...container.querySelectorAll('button')].find((el) => el.textContent?.includes('Save to Friday'))!;
    await act(async () => { button.click(); });
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    expect(JSON.parse(localStorage.getItem('friday-items-v1')!)).toHaveLength(1);
    expect(JSON.parse(localStorage.getItem('friday-items-v1')!)[0].id).toBe('server-1');
  });

  it('uses distinct recovery keys for different legacy items', async () => {
    localStorage.setItem('friday-items-v1', JSON.stringify([
      { id: 'item-123', title: 'First', type: 'task', status: 'open', createdAt: '2026-12-12' },
      { id: 'item-456', title: 'Second', type: 'task', status: 'open', createdAt: '2026-12-12' },
    ]));
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    const keys: string[] = [];
    fetchMock.mockImplementation((path, init) => {
      if (path === '/v1/items' && init?.method === 'POST') {
        keys.push((init.headers as Record<string, string>)['Idempotency-Key']);
        return Promise.resolve(json({ ...savedItem, id: `server-${keys.length}` }, 201));
      }
      return base(path, init);
    });
    await mount();
    for (let index = 0; index < 2; index++) {
      const button = [...container.querySelectorAll('button')].find((el) => el.textContent?.includes('Save to Friday'))!;
      await act(async () => { button.click(); });
    }
    expect(keys).toHaveLength(2);
    expect(keys[0]).not.toBe(keys[1]);
  });

  it('does not change item status when the server rejects an update', async () => {
    mockRequests([savedItem]);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => init?.method === 'PATCH'
      ? Promise.resolve(json({ detail: 'failed' }, 500)) : base(path, init));
    await mount();
    const button = container.querySelector<HTMLButtonElement>('button[aria-label="Mark Submit demo done"]')!;
    await act(async () => { button.click(); });
    expect(button.getAttribute('aria-pressed')).toBe('false');
    expect(toast.error).toHaveBeenCalledOnce();
  });

  it('warns about an uncertain delete and reconciles it on refresh', async () => {
    let serverItems: unknown[] = [savedItem];
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => {
      if (path.startsWith('/v1/items?')) return Promise.resolve(json({ items: serverItems }));
      if (init?.method === 'DELETE') {
        serverItems = [];
        return Promise.reject(new Error('response lost after deletion'));
      }
      return base(path, init);
    });
    await mount();
    const button = container.querySelector<HTMLButtonElement>('button[aria-label="Remove Submit demo"]')!;
    await act(async () => { button.click(); });
    expect(container.textContent).toContain('Submit demo');
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('may have completed'));
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    expect(container.textContent).not.toContain('Submit demo');
  });

  it('refreshes items captured outside the page when the window regains focus', async () => {
    mockRequests();
    await mount();
    mockRequests([savedItem]);
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    expect(container.textContent).toContain('Submit demo');
  });

  it('does not replace a new save with an older refresh response', async () => {
    mockRequests();
    await mount();
    const base = fetchMock.getMockImplementation()!;
    let finishRefresh!: (response: Response) => void;
    fetchMock.mockImplementation((path, init) => {
      if (path.startsWith('/v1/items?')) {
        return new Promise<Response>((resolve) => { finishRefresh = resolve; });
      }
      if (path === '/v1/items' && init?.method === 'POST') return Promise.resolve(json(savedItem, 201));
      return base(path, init);
    });
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    await enterTitle('Submit demo');
    await submit();
    expect(container.textContent).toContain('Submit demo');
    await act(async () => { finishRefresh(json({ items: [] })); });
    expect(container.textContent).toContain('Submit demo');
  });
});

describe('Today brief and reminders', () => {
  it('checks the decision and notification receipts before changing the displayed state', async () => {
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    let decision;
    fetchMock.mockImplementation((path, init) => {
      if (path === '/v1/repetitions/rules') return Promise.resolve(json({ rules: [
        { id: 'r3', created_at: 'v1', supported: true, status: 'proposed', proposal_text: 'Check labs' },
      ] }));
      if (path.endsWith('/decide')) {
        decision = JSON.parse(String(init?.body));
        return Promise.resolve(json({ id: 'r3', status: 'rejected', confirmed: false }));
      }
      if (path.includes('/notifications?')) return Promise.resolve(json({
        notifications: [{ id: 'lab', subject: 'Lab due', body: 'Submit report' }],
      }));
      if (path.endsWith('/read')) return Promise.resolve(json({ id: 'wrong', is_read: true }));
      return base(path, init);
    });
    await mount();
    for (const label of ['Accept', 'Mark read']) {
      const button = [...container.querySelectorAll('button')].find(el => el.textContent?.trim() === label)!;
      await act(async () => { button.click(); });
    }
    expect(decision).toEqual({ decision: 'accept', version: 'v1' });
    expect(toast.error).toHaveBeenCalledTimes(2);
    expect(toast.success).not.toHaveBeenCalled();
    expect(container.textContent).toContain('Check labs');
    expect(container.textContent).toContain('Lab due');
  });

  it('shows the brief supplied by the backend', async () => {
    mockRequests();
    await mount();
    expect(container.textContent).toContain('Morning brief');
    expect(container.textContent).toContain('All clear');
  });

  it('saves brief section preferences and refreshes the brief', async () => {
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    let included = ['open_tasks'];
    fetchMock.mockImplementation((path, init) => {
      if (path === '/v1/brief') {
        return Promise.resolve(json({ text: 'Brief', preferences: {
          included_sections: included, excluded_sections: [],
        } }));
      }
      if (path === '/v1/brief/preferences' && init?.method === 'POST') {
        included = [];
        return Promise.resolve(json({ included_sections: [], excluded_sections: ['open_tasks'] }));
      }
      return base(path, init);
    });
    await mount();
    const label = [...container.querySelectorAll('label')].find((el) => el.textContent?.includes('Open tasks'))!;
    const checkbox = label.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    expect(checkbox.checked).toBe(true);
    await act(async () => { checkbox.click(); });
    expect(checkbox.checked).toBe(false);
    const request = fetchMock.mock.calls.find(([path]) => path === '/v1/brief/preferences');
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({ exclude: 'open_tasks' });
  });

  it('shows unread reminders and removes one only after the server confirms', async () => {
    mockRequests();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((path, init) => {
      if (path === '/v1/reminders/notifications?unread_only=true') {
        return Promise.resolve(json({ notifications: [{
          id: 'notice-1', subject: 'Deadline today', body: 'Submit your demo', created_at: '',
        }] }));
      }
      if (path === '/v1/reminders/notifications/notice-1/read' && init?.method === 'POST') {
        return Promise.resolve(json({ id: 'notice-1', is_read: true }));
      }
      return base(path, init);
    });
    await mount();
    expect(container.textContent).toContain('Deadline today');
    const button = [...container.querySelectorAll('button')].find((el) => el.textContent === 'Mark read')!;
    await act(async () => { button.click(); });
    expect(container.textContent).not.toContain('Deadline today');
  });
});


function overview() {
  return {
    settings: {
      version: 0, learning: true, suggestions: true, deadlines: true, portfolio: true,
      routines: true, pause_reminders: false, horizon_days: 2, quiet_start: '', quiet_end: '',
    }, day: '2026-12-20',
    activity: [] as unknown[], suggestions: [] as unknown[], quiet: false, scheduler_running: false,
  };
}

it('snoozes only the displayed suggestion and verifies the receipt', async () => {
  mockRequests([savedItem]);
  const base = fetchMock.getMockImplementation()!;
  let accepted = false;
  let tries = 0;
  const card = { id: 'a', kind: 'deadline', source_id: 'server-1', title: 'Exam', reason: 'Due today' };
  fetchMock.mockImplementation((path, init) => {
    if (path === '/v1/repetitions/assistance') {
      return Promise.resolve(json({ ...overview(), suggestions: accepted ? [] : [card] }));
    }
    if (path.endsWith('/suggestions/a/respond')) {
      expect(JSON.parse(String(init?.body))).toEqual({ decision: 'snooze', day: '2026-12-20' });
      accepted = ++tries > 1;
      return Promise.resolve(json({ id: accepted ? 'a' : 'b', decision: 'snooze' }));
    }
    return base(path, init);
  });
  await mount();
  const click = () => [...container.querySelectorAll('button')].find(b => b.textContent === 'Snooze until tomorrow')!.click();
  await act(async () => click());
  expect(container.textContent).toContain('Could not confirm this choice');
  expect(container.textContent).toContain('Due today');
  await act(async () => click());
  expect(container.textContent).not.toContain('Due today');
  expect(container.textContent).toContain(savedItem.title);
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'PATCH')).toBe(false);
});


it('submits versioned quiet times and learning preferences and rejects missing acknowledgements', async () => {
  mockRequests();
  const base = fetchMock.getMockImplementation()!;
  const view = overview();
  let writes = 0;
  fetchMock.mockImplementation(async (path, init) => {
    if (path !== '/v1/repetitions/assistance') return base(path, init);
    if (init?.method !== 'PATCH') return json(view);
    const data = JSON.parse(String(init.body));
    expect(data).toEqual({ ...view.settings, learning: false, quiet_start: '23:00', quiet_end: '08:00' });
    if (++writes === 1) return json({ version: 1 });
    view.settings = { ...data, version: 1 };
    return json(view.settings);
  });
  await mount();
  const form = container.querySelector('form[aria-label="Assistance preferences"]')!;
  const field = (key: string) => form.querySelector<HTMLInputElement>('[name="' + key + '"]')!;
  field('start').value = '23:00';
  field('learning').checked = false;
  const save = () => act(async () => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  });
  await save();
  expect(container.textContent).toContain('Choose two different quiet times');
  field('end').value = '08:00';
  await save();
  expect(container.textContent).toContain('Could not verify these settings');
  await save();
  expect(container.textContent).toContain('Preferences saved');
  expect(writes).toBe(2);
});


it('requires approval of an edited weekly schedule and can stop the confirmed rule', async () => {
  mockRequests();
  const base = fetchMock.getMockImplementation()!;
  const requests: unknown[] = [];
  const rule = { id: 'r', created_at: 'v1', supported: true, label: 'check projects',
    status: 'proposed', suggested_schedule: '0 9 * * *', proposal_text: 'Check your projects?' };
  fetchMock.mockImplementation(async (path, init) => {
    if (path === '/v1/repetitions/rules') return json({ rules: [rule] });
    if (!path.endsWith('/r/decide')) return base(path, init);
    const body = JSON.parse(String(init?.body));
    requests.push(body);
    const accepted = body.decision === 'change';
    return json({ ...rule, suggested_schedule: body.updated_schedule, status: accepted ? 'accepted' : 'rejected',
      confirmed: accepted, decided_at: accepted ? 'v2' : 'v3' });
  });
  await mount();
  const form = container.querySelector('form[aria-label="Schedule for check projects"]')!;
  form.querySelector<HTMLSelectElement>('select')!.value = '1';
  form.querySelector<HTMLInputElement>('input')!.value = '07:15';
  expect(requests).toHaveLength(0);
  await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
  expect(container.textContent).toContain('Approved · Monday at 07:15');
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'Stop reminder')!.click(); });
  expect(requests).toEqual([
    { decision: 'change', version: 'v1', updated_schedule: '15 7 * * 1' },
    { decision: 'reject', version: 'v2' },
  ]);
  expect(container.textContent).not.toContain('Approved · Monday');
});


it('distinguishes a stopped scheduler from earlier delivery outcomes', async () => {
  mockRequests();
  const base = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (path, init) => path === '/v1/repetitions/assistance'
    ? json({ ...overview(), activity: [
      { day: '2026-12-12', rule_id: 'old', status: 'unconfirmed', delivered_via: [], unconfirmed: [] },
      { day: '2026-12-12', rule_id: null, status: 'partial', delivered_via: ['web'], unconfirmed: ['email'] },
    ] }) : base(path, init));
  await mount();
  expect(container.textContent).toContain('Scheduler stopped');
  const history = container.querySelector('[aria-label="Scheduled reminder activity"]')!;
  expect(history.textContent).toContain('Delivery unconfirmed');
  expect(history.textContent).toContain('Partly delivered');
  expect(history.textContent).toContain('Confirmed via web');
  expect(history.textContent).toContain('Unconfirmed via email');
  expect(history.textContent).not.toContain('Confirmed via email');
});


it('opens a new proposal only after refreshing routines from another client', async () => {
  mockRequests();
  const base = fetchMock.getMockImplementation()!;
  const rule = { id: 'fresh', label: 'check brief', status: 'proposed', supported: true, created_at: 'today' };
  let available = false;
  fetchMock.mockImplementation(async (path, init) => {
    if (path === '/v1/repetitions/rules') return json({ rules: available ? [rule] : [] });
    if (path === '/v1/repetitions/assistance') return json({ ...overview(), suggestions: [
      { id: 'card', source_id: 'fresh', kind: 'routine', title: 'Brief', reason: 'Repeated requests' },
    ] });
    return base(path, init);
  });
  await mount();
  available = true;
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'Review routine')!.click(); });
  expect(container.querySelector<HTMLDetailsElement>('#pending-routines')!.open).toBe(true);
  expect(container.querySelector('#routine-fresh')?.textContent).toContain('check brief');
  expect(fetchMock.mock.calls.some(([path]) => path.endsWith('/decide'))).toBe(false);
});
