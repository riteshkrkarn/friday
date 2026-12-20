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
      send('tool_call_start', { id: '1', operation: 'morning_brief' });
    });
    expect(container.textContent).toContain('Running Morning brief');
    await act(async () => {
      send('tool_result', { id: '1', status: 'success', reused: true });
      send('tool_call_start', { id: '2', operation: 'reminder_preview' });
      send('tool_result', { id: '2', status: 'failure' });
      send('tool_call_start', { id: '3', operation: 'get' });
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
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});
