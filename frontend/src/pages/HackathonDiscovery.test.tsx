// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../lib/api';
import { HackathonDiscovery } from './HackathonDiscovery';
import { MatchBadge, ScheduleProvider } from './HackathonSchedule';
import { HackathonsPage } from './HackathonsPage';
import type { Hackathon } from './hackathons';

vi.mock('../lib/api', () => ({ apiFetch: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const navigate = vi.hoisted(() => vi.fn());
vi.mock('react-router', () => ({ useNavigate: () => navigate }));

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { 'Content-Type': 'application/json' },
});
const api = vi.mocked(apiFetch);
const tracked = vi.fn();
let root: Root;
let host: HTMLDivElement;
let events: Hackathon[];

function button(name: string) {
  return [...host.querySelectorAll('button')].find(b => {
    const label = b.textContent?.trim();
    return label === name || label?.startsWith(name + ' ');
  })!;
}

async function click(name: string) {
  await act(async () => { button(name).click(); });
}

async function mount() {
  await act(async () => {
    root.render(<HackathonDiscovery canTrack items={[]} onTracked={tracked} onViewItem={vi.fn()} />);
  });
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  tracked.mockReset();
  navigate.mockReset();
  events = ['devpost', 'devfolio'].map((source, index) => ({
    id: source + ':1', revision: 'v1', title: index ? 'City Builds' : 'Winter Challenge',
    ignored: false, match: index ? 'possible' : 'matched', reasons: [], missing: [],
    profile: 'AI', dates_changed: false, item: null,
    listings: [{
      source: index ? 'devfolio' : 'devpost', topics: [], summary: '', timezone: null,
      mode: index ? 'in_person' : 'remote', location: index ? 'Goa' : null,
      registration_ends_at: null, submission_deadline: index ? null : '2027-01-12',
      starts_at: index ? '2027-02-03T09:00:00Z' : null, ends_at: null,
      url: 'https://example.org/' + index,
    }],
  }));
  const source = { listing_count: 1, error: null, last_success_at: null };
  api.mockReset().mockImplementation(async (path, init) => {
    if (path.startsWith('/v1/items?')) return json({ items: [] });
    if (path.endsWith('/schedule')) return json({
      enabled: false, alerts: false, local_time: '08:00', timezone: 'UTC',
      ...JSON.parse(String(init?.body || '{}')),
    });
    if (path.endsWith('/profiles')) return json({ AI: { enabled: true, modes: [], topics: ['AI'], locations: [], keywords: [] } });
    if (path.includes('?include_ignored=true')) return json({
      sources: { devpost: source, devfolio: source }, events, total: events.length,
    });
    if (path.endsWith('/actions')) {
      const body = JSON.parse(String(init?.body));
      const event = events.find(e => e.id === body.event_id)!;
      if (body.action === 'ignore' || body.action === 'restore') event.ignored = body.action === 'ignore';
      else event.item = { id: 'saved', title: event.title, status: 'open', due_date: body.due_date };
      return json({ item: event.item, action: body.action });
    }
    throw new Error('Unexpected request ' + path);
  });
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

it('opens standalone discovery and links a tracked event back to Today', async () => {
  await act(async () => root.render(<HackathonsPage />));
  expect(host.textContent).toContain('Discover hackathons');
  expect(host.textContent).not.toContain('Back to Today');
  expect(api.mock.calls.some(([path]) => path.includes('item_type=hackathon'))).toBe(true);
  expect(api.mock.calls.some(([path]) => path.startsWith('/v1/brief'))).toBe(false);
  await click('Matches');
  await click('Interested');
  await click('Save to Today');
  await click('View in Today');
  expect(navigate).toHaveBeenCalledWith('/today#item-saved');
});

it('requires separate opt-ins for the schedule and match alerts', async () => {
  await act(async () => root.render(<ScheduleProvider><HackathonsPage /></ScheduleProvider>));
  await click('Schedule');
  const [refresh, alerts] = host.querySelectorAll<HTMLInputElement>('.hf-schedule input[type=checkbox]');
  expect(refresh.checked).toBe(false);
  expect(alerts.disabled).toBe(true);
  await act(async () => refresh.click());
  expect(alerts.checked).toBe(false);
  await act(async () => alerts.click());
  await click('Save schedule');
  const save = api.mock.calls.find(([path, init]) => path.endsWith('/schedule') && init?.method === 'PUT');
  expect(JSON.parse(String(save?.[1]?.body))).toEqual({ enabled: true, local_time: '08:00', alerts: true });
  expect(button('Daily · 08:00')).toBeTruthy();
});

it('shares the unread summary with the sidebar and acknowledges only that day', async () => {
  const original = api.getMockImplementation()!;
  api.mockImplementation(async (path, init) => path.includes('/schedule') ? json({
    enabled: true, alerts: true, local_time: '08:00', timezone: 'UTC',
    summary: { day: '2026-12-04', unread: init?.method !== 'POST',
      events: [{ id: 'devpost:1', title: 'New event', url: 'https://example.org/new' }] },
  }) : original(path, init));
  await act(async () => root.render(<ScheduleProvider><MatchBadge /><HackathonsPage /></ScheduleProvider>));
  expect(host.querySelector('details a')?.getAttribute('href')).toBe('https://example.org/new');
  expect(host.querySelector('[aria-label="1 new match"]')).toBeTruthy();
  await click('Mark as read');
  expect(api.mock.calls.some(([path, init]) =>
    path.endsWith('/schedule/read?day=2026-12-04') && init?.method === 'POST')).toBe(true);
  expect(host.querySelector('details')).toBeNull();
  expect(host.querySelector('[aria-label="1 new match"]')).toBeNull();
});

it('filters cached events without a live refresh and restores ignored events', async () => {
  await mount();
  await click('Matches');
  expect(host.textContent).not.toContain('City Builds');
  await click('Possible');
  expect(host.textContent).toContain('City Builds');
  await click('Ignore');
  expect(host.textContent).not.toContain('City Builds');
  await click('Ignored');
  await click('Restore');
  await click('All events');
  expect(host.textContent).toContain('City Builds');
  expect(api.mock.calls.some(([url]) => url.endsWith('/refresh'))).toBe(false);
  expect(tracked).not.toHaveBeenCalled();
});

it('asks before saving a date and reuses the linked item when joining', async () => {
  await mount();
  await click('Matches');
  await click('Interested');
  expect(host.querySelector<HTMLInputElement>('input[type=date]')?.value).toBe('2027-01-12');
  expect(events[0].item).toBeNull();
  await click('Save to Today');
  expect(tracked).toHaveBeenCalledWith(expect.objectContaining({ id: 'saved', due_date: '2027-01-12' }));
  await click('Joined');
  await click('Clear date');
  await click('Save to Today');
  const calls = api.mock.calls.filter(([path]) => path.endsWith('/actions'));
  expect(JSON.parse(String(calls[1][1]?.body))).toEqual({
    event_id: 'devpost:1', revision: 'v1', action: 'joined', due_date: null,
  });
});

it('keeps event starts out of deadlines and reports a conflicting edit', async () => {
  events[1].listings[0].ends_at = '2027-02-03T09:01:00Z';
  await mount();
  await click('Possible');
  expect(host.textContent).toContain('Check the schedule on the event site.');
  await click('Interested');
  expect(host.querySelector<HTMLInputElement>('input[type=date]')?.value).toBe('');
  api.mockResolvedValueOnce(json({ detail: 'The selected item changed.' }, 409));
  await click('Save to Today');
  expect(tracked).not.toHaveBeenCalled();
  expect(host.querySelector('[role=alert]')?.textContent).toContain('The selected item changed.');
});
