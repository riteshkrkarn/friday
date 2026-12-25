// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { beforeEach, afterEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../lib/api';
import { QuotasPage } from './QuotasPage';

vi.mock('../lib/api', () => ({ apiFetch: vi.fn(), getBase: () => '' }));

const at = 1800000000;
function snapshot() {
  const metric = { used: 20, remaining: 80, limit: 100, next_at: at + 45, reset_at: at + 120 };
  const metrics = {
    rpd: { ...metric, remaining: 40, provider_remaining: 40, provider_reset_at: at + 3600 },
    tpd: metric, rpm: { ...metric, used: 1, limit: 10, remaining: 9 }, tpm: metric,
  };
  const unknown = { ...metric, limit: null, remaining: null };
  return {
    as_of: at, enabled: true,
    groq: { enabled: true, models: [{ id: 'groq/openai/gpt-oss-120b', role: 'Primary', metrics }] },
    cloudflare: { enabled: true,
      shared: { used: 200, limit: 8000, remaining: 7800, reset_at: at + 7200, unattributed: 50 },
      models: [
        { id: 'cloudflare/openai/gpt-oss-120b', role: 'Fallback', used: 100, held: 0, requests: 1 },
        { id: 'cloudflare/openai/gpt-oss-20b', role: 'Background', used: 35, held: 15, requests: 3 },
      ],
    },
    vaaya: { enabled: true,
      shared: { tpd: { ...metric, limit: 200000, remaining: 199980 }, rpd: unknown,
        tpm: unknown, rpm: { ...metric, used: 1, limit: 30, remaining: 29 } },
      models: [{ id: 'vaaya/openai/gpt-oss-120b:free', role: 'Manual',
        metrics: { tpd: unknown, rpd: unknown, tpm: unknown, rpm: unknown } }],
    },
    nvidia: { enabled: true, cooldown_until: at + 32, models: [{
      id: 'nvidia/idle', role: 'Manual', metrics: { rpd: unknown, tpd: unknown, tpm: unknown, rpm: unknown },
    }] },
  };
}

let root: Root;
let view: HTMLElement;
const fetch = vi.mocked(apiFetch);
beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  vi.setSystemTime(0); // Deliberately different from the server clock.
  view = document.createElement('div');
  root = createRoot(view);
  fetch.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  vi.useRealTimers();
});

async function click(text: string) {
  const btn = Array.from(view.querySelectorAll('button')).find(b => b.textContent?.includes(text))!;
  await act(async () => btn.click());
}

it('reads Google plan limits only on demand and keeps them separate from gateway polling', async () => {
  fetch.mockResolvedValueOnce(Response.json(snapshot()));
  await act(async () => root.render(<QuotasPage />));
  expect(fetch).toHaveBeenCalledTimes(1);
  fetch.mockResolvedValueOnce(Response.json({ windows: [
    { name: 'Five Hour Limit Remaining', remaining: 0.875, reset_at: '2026-12-25T12:00:00Z' },
    { name: 'Weekly Limit Remaining', remaining: 0, reset_at: '2027-01-01T12:00:00Z' },
  ] }));
  await click('Check Antigravity');
  expect(fetch).toHaveBeenLastCalledWith('/api/antigravity/usage', expect.objectContaining({
    headers: expect.objectContaining({ 'X-Friday-Antigravity': '1' }), cache: 'no-store',
  }));
  const panel = view.querySelector('[aria-label="Antigravity plan"]')!;
  expect(panel.textContent).toContain('87.5%');
  expect(panel.textContent).toContain('100% used');
  expect(panel.querySelectorAll('time')).toHaveLength(2);
  fetch.mockResolvedValueOnce(Response.json(snapshot()));
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(fetch.mock.calls.filter(([url]) => url.includes('antigravity'))).toHaveLength(1);
});

it('distinguishes local releases, provider forecasts, holds and unknown limits', async () => {
  fetch.mockResolvedValueOnce(Response.json(snapshot()));
  await act(async () => root.render(<QuotasPage />));
  expect(view.textContent).toContain('40 left');
  expect(view.textContent).toContain('60 / 100');
  await click('GPT-OSS 120B');
  expect(view.textContent).toContain('20 in Friday');
  expect(view.textContent).toContain('Provider estimate');
  expect(view.textContent).toContain('Window clears');
  await click('1 minute');
  expect(view.querySelector('.quota-record .quota-row')?.textContent).toContain('9 left');
  await click('Cloudflare');
  expect(view.textContent).toContain('00:00 UTC');
  expect(view.textContent).toContain('50 Neurons');
  const input = view.querySelector('input')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'background');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(view.textContent).toContain('GPT-OSS 20B');
  expect(view.textContent).not.toContain('GPT-OSS 120B');
  await click('NVIDIA NIM');
  expect(view.textContent).toContain('Gateway cooldown ends 32s');
  expect(view.textContent).toContain('No model limit reported');
  expect(view.querySelector('.quota-record')?.textContent).not.toContain('left');
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  expect(view.textContent).toContain('Gateway cooldown ends 31s');
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('shows one shared Vaaya balance and the IST reset separately from minute limits', async () => {
  fetch.mockResolvedValueOnce(Response.json(snapshot()));
  await act(async () => root.render(<QuotasPage />));
  await click('Vaaya');
  expect(view.textContent).toContain('Today (IST)');
  expect(view.textContent).toContain('midnight IST');
  expect(view.textContent).toContain('GPT-OSS 120B');
  expect(view.textContent).toContain('Daily reset');
  expect(view.querySelectorAll('.quota-meter')).toHaveLength(1);
  await click('1 minute');
  expect(view.textContent).toContain('29 left');
  expect(view.textContent).not.toContain('Daily reset');
});

it('separates lifetime, monthly and rolling public gateway budgets', async () => {
  const base = snapshot();
  const budget = { unit: 'INR', limit: 100, used: 0.03, remaining: 99.97, held: 0,
    reset_at: null, models: { 'sarvam/sarvam-105b': 0.03 } };
  fetch.mockResolvedValueOnce(Response.json({
    ...base,
    sarvam: { ...base.vaaya, budget, models: [
      { ...base.vaaya.models[0], id: 'sarvam/sarvam-105b' },
    ] },
    nabh: { ...base.vaaya, budget: { ...budget, limit: 50, remaining: 49.97, reset_at: at + 500 } },
    freemodel: { ...base.vaaya, budget: { ...budget, unit: 'tokens', used: 300, held: 33,
      remaining: 700, limit: 1000, reset_at: at + 120 } },
  }));
  await act(async () => root.render(<QuotasPage />));
  await click('Sarvam');
  expect(view.textContent).toContain('never resets');
  expect(view.querySelector('.quota-pool')?.textContent).toContain('₹99.97 left');
  await click('105B');
  expect(view.textContent).toContain('₹0.03 used in this budget period');
  await click('Nabh');
  expect(view.textContent).toContain('Monthly reset');
  await click('FreeModel');
  expect(view.textContent).toContain('Next local release');
  expect(view.textContent).toContain('33 plan tokens reserved');
});

it('refreshes, flags stale data and recovers on manual refresh', async () => {
  fetch.mockResolvedValueOnce(Response.json(snapshot()))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ enabled: false }));
  await act(async () => root.render(<QuotasPage />));
  expect(fetch).toHaveBeenCalledWith('/v1/quotas', expect.objectContaining({ cache: 'no-store' }));
  await act(async () => vi.advanceTimersByTimeAsync(15000));
  expect(view.querySelector('[role=alert]')?.textContent).toContain('last snapshot');
  expect(view.textContent).toContain('40 left');
  await click('Refresh');
  expect(view.textContent).toContain('Quota tracking is off');
  expect(view.querySelector('[role=alert]')).toBeNull();
});

it('never overlaps polls and cancels pending work on navigation', async () => {
  fetch.mockImplementation(() => new Promise(() => {}));
  await act(async () => root.render(<QuotasPage />));
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(fetch).toHaveBeenCalledTimes(1);
  const signal = fetch.mock.calls[0][1]?.signal;
  await act(async () => root.render(null));
  expect(signal?.aborted).toBe(true);
});

it('shows successful Chat estimates separately for each gateway', async () => {
  fetch.mockResolvedValueOnce(Response.json({ ...snapshot(), compression: [
    { provider: 'groq', model: 'test-one', original: 400, optimized: 300, steps: 2, recoveries: 1 },
    { provider: 'groq', model: 'test-two', original: 600, optimized: 400, steps: 3, recoveries: 1 },
  ] }));
  await act(async () => root.render(<QuotasPage />));
  const panel = () => view.querySelector('.quota-compression')!;
  expect(panel().textContent).toContain('300 estimated input tokens saved (30%)');
  expect(panel().textContent).toContain('5 successful model steps');
  expect(panel().textContent).toContain('2 excerpt lookups');
  await click('Cloudflare');
  expect(panel().textContent).toContain('No measured Chat steps');
});
