// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';

vi.mock('../../lib/api', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../../lib/api';
import { AIUsage } from './AIUsage';

it('keeps measured duration separate from optional provider timings and zero queue time', async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  const root = createRoot(container);
  vi.mocked(apiFetch).mockResolvedValueOnce(Response.json({
    enabled: true, exporting: false, calls: [
      { provider: 'groq', extra: {}, success: true, first_token_latency_ms: 12,
        latency_ms: 110, timing: { request_ms: 101, queue_ms: 0, prompt_ms: 0.003,
          generation_ms: 60, provider_total_ms: 61 } },
      { provider: 'nvidia', extra: {}, success: true, timing: { request_ms: 82 } },
      { provider: 'old', extra: {}, success: false, latency_ms: 15 },
    ],
  }));
  await act(async () => root.render(<AIUsage />));
  const [groq, nim, old] = Array.from(container.querySelectorAll('tbody td:nth-child(4)'), cell => cell.textContent);
  for (const value of ['101 ms', 'First token 12 ms', 'Queue 0 ms', 'Prompt <0.01 ms',
    'Generation 60 ms', 'Provider total 61 ms']) expect(groq).toContain(value);
  expect(nim).toBe('82 ms');
  expect(old).toBe('15 ms');
  await act(async () => root.unmount());
});

it('shows sub-millisecond validation and tool timing even for a local Chat', async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  const root = createRoot(container);
  vi.mocked(apiFetch).mockResolvedValueOnce(Response.json({
    enabled: true, local: true, exporting: false, calls: [],
    chat_latency: [{
      session_id: 'local-run', at: 1, stream: true, interrupted: false, http_status: 200,
      preprocessing_ms: 4, provider_ms: 0, provider_count: 0, tool_ms: 3, tool_count: 1,
      validation_ms: 0.004, validation_count: 1, other_ms: 2, total_ms: 9.004,
    }],
  }));
  await act(async () => root.render(<AIUsage />));
  expect(container.querySelector('summary')?.textContent).toContain('Chat latency');
  expect(container.querySelector('tbody')?.textContent).toContain('local-run');
  expect(Array.from(container.querySelectorAll('td')).slice(1).map(cell => cell.textContent))
    .toEqual(['4', '0 (0)', '3 (1)', '<0.01 (1)', '2', '9']);
  await act(async () => root.unmount());
});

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
