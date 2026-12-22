// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { useAppStore } from '../../lib/store';
import { InputArea } from './InputArea';
import { MessageBubble } from './MessageBubble';

vi.mock('../../lib/api', () => ({
  fetchSavings: vi.fn(async () => ({})), getBase: () => '', authHeaders: () => ({}),
}));
vi.mock('../../hooks/useSpeech', () => ({
  useSpeech: () => ({ state: 'idle', available: false, startRecording: vi.fn(), stopRecording: vi.fn() }),
}));
vi.mock('./SpeakMessageButton', () => ({ SpeakMessageButton: () => null }));
vi.mock('./RouteStrip', () => ({ RouteStrip: () => null }));

function Reply() {
  const last = useAppStore(s => s.messages[s.messages.length - 1]);
  const streaming = useAppStore(s => s.streamState.isStreaming);
  return last?.role === 'assistant' ? <MessageBubble message={last} isLive={streaming} /> : null;
}

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it.each([true, false])('stores a streamed plan only after completion (finished=%s)', async finished => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  const review = {
    kind: 'plan', start: '2026-12-23', end: '2026-12-23', limit: 0, window: '',
    sessions: [], omitted: [], portfolio: [], projects_only: false, daily_caps: {},
    revision: false, can_save: false,
  };
  const data = JSON.stringify({ review, choices: [{ delta: { content: 'Full plan' } }] });
  const request = vi.fn(async () => new Response('data: ' + data + '\n\n' + (finished ? 'data: [DONE]\n\n' : '')));
  vi.stubGlobal('fetch', request);
  useAppStore.setState({ selectedModel: 'local', modelLoading: false, deepResearch: true, activeId: null, messages: [] });
  try {
    await act(async () => root.render(<><Reply /><InputArea /></>));
    await act(async () => {
      window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'Plan my day' }));
    });
    expect(useAppStore.getState().deepResearch).toBe(false);
    expect(request).not.toHaveBeenCalled();
    await act(async () => { container.querySelector<HTMLButtonElement>('[aria-label="Send message"]')!.click(); });
    const state = useAppStore.getState();
    await act(async () => state.loadMessages(state.activeId));
    const messages = useAppStore.getState().messages;
    expect(messages[messages.length - 1].review).toEqual(finished ? review : undefined);
    expect(!!container.querySelector('.plan-summary')).toBe(finished);
    expect(container.textContent).toContain('Full plan');
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});

it('shows a live operation and keeps fast, reused, failed and unfinished results in the reply', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  let events!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({ start(controller) { events = controller; } });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, {
    headers: { 'Content-Type': 'text/event-stream' },
  })));
  const send = (event: string, fields: Record<string, unknown>) => {
    events.enqueue(new TextEncoder().encode('event: ' + event + '\ndata: ' +
      JSON.stringify({ tool: 'item_store', ...fields }) + '\n\n'));
  };
  useAppStore.setState({ selectedModel: 'cloud', modelLoading: false, deepResearch: false, activeId: null, messages: [] });
  try {
    await act(async () => root.render(<><Reply /><InputArea /></>));
    await act(async () => {
      window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'Show my morning brief' }));
    });
    await act(async () => { container.querySelector<HTMLButtonElement>('[aria-label="Send message"]')!.click(); });
    await act(async () => {
      send('specialist_progress', { role: 'research', status: 'running', sources: 0, reused: 0 });
      send('specialist_progress', { role: 'private', status: 'complete', sources: 0, reused: 0 });
      send('tool_call_start', { id: '1', operation: 'morning_brief' });
    });
    expect(container.textContent).toContain('Running Morning brief');
    expect(container.textContent).toContain('Opportunity researchRunning');
    expect(container.textContent).not.toContain('private');
    await act(async () => {
      send('tool_result', { id: '1', status: 'success', reused: true });
      send('tool_call_start', { id: '2', operation: 'reminder_preview' });
      send('tool_result', { id: '2', status: 'failure' });
      send('tool_call_start', { id: '3', operation: 'get' });
      send('specialist_progress', { role: 'research', status: 'partial', sources: 2, reused: 1, secret: 'private' });
      send('specialist_progress', { role: 'planner', status: 'running', sources: 0, reused: 0 });
      send('request_interrupted', { reason: 'timeout' });
      events.enqueue(new TextEncoder().encode('data: {"choices":[{"delta":{"content":"Partial answer"}}]}\n\ndata: [DONE]\n\n'));
      events.close();
    });
    expect(container.textContent).toContain('Partial answer');
    expect(container.textContent).toContain('1 of 3 steps completed');
    expect(container.textContent).toContain('1 reused');
    expect(container.textContent).toContain('1 failed');
    expect(container.textContent).toContain('1 unconfirmed');
    expect(container.textContent).toContain('Retry request');
    expect(container.textContent).not.toContain('Running Morning brief');
    const state = useAppStore.getState();
    await act(async () => state.loadMessages(state.activeId));
    expect(container.textContent).toContain('Check unconfirmed actions');
    expect(container.textContent).toContain('Opportunity researchPartial · 2 sources · 1 reused');
    expect(container.textContent).toContain('Session planningInterrupted');
    expect(state.messages[state.messages.length - 1]?.specialists).toHaveLength(2);
    expect(JSON.stringify(state.messages[state.messages.length - 1]?.specialists)).not.toContain('private');
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});
