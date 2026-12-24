// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';

vi.mock('../../lib/api', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../../lib/api';
import { AIUsage } from './AIUsage';

it('shows attempts, missing units and delivery status only when enabled', async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  const root = createRoot(container);
  const fetch = vi.mocked(apiFetch);
  const respond = (value: unknown) => fetch.mockResolvedValueOnce(Response.json(value));
  respond({ enabled: false, error: '' });
  await act(async () => root.render(<AIUsage />));
  expect(container.textContent).toBe('');
  const call = {
    agent_id: 'planner', session_id: 'test-run', provider: 'nvidia', model: 'nim',
    success: false, extra: { provider_status: 429 }, pricing: 'unchecked', latency_ms: 500,
  };
  respond({
    enabled: true, queued: 2, retrying: 1, dropped: 0,
    calls: [call, { ...call, provider: 'groq', success: true, input_tokens: 120,
      output_tokens: 30, extra: {}, pricing: 'verified' }],
  });
  await act(async () => root.render(<AIUsage key="enabled" />));
  expect(container.querySelectorAll('tbody tr')).toHaveLength(2);
  expect(container.textContent).toContain('Usage unknown');
  expect(container.textContent).toContain('120 in / 30 out');
  expect(container.textContent).toContain('2 queued');
  expect(container.textContent).toContain('429');
  expect(fetch).toHaveBeenCalledWith('/v1/telemetry/ai', expect.anything());
  respond({ enabled: true, queued: 0, retrying: 0, dropped: 0, calls: [] });
  await act(async () => container.querySelector('button')!.click());
  expect(container.textContent).toContain('No AI calls recorded');
  await act(async () => root.unmount());
});

it('shows local counts and clearly separates estimates from provider totals', async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  const root = createRoot(container);
  vi.mocked(apiFetch).mockResolvedValueOnce(Response.json({
    enabled: true, local: true, exporting: false, agent_runs: { completed: 1 },
    last_24h: [{ provider: 'groq', model: 'gpt', attempts: 2, last_minute: 2,
      retries: 1, fallbacks: 0, failures: 1, limited: 1, input_tokens: 50,
      output_tokens: 10, cached_tokens: 3, missing_usage: 1 }],
    calls: [{ provider: 'groq', model: 'gpt', kind: 'retry', estimated_input_tokens: 40,
      extra: { provider_status: 429 }, success: false }],
  }));
  await act(async () => root.render(<AIUsage />));
  expect(container.textContent).toContain('1 completed');
  expect(container.textContent).toContain('50 / 10');
  expect(container.textContent).toContain('~40 in / — out');
  expect(container.textContent).toContain('MetricAI export is off');
  expect(container.textContent).not.toContain('queued');
  await act(async () => root.unmount());
});
