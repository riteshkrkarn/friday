// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';

const sent = vi.hoisted(() => ({ requests: [] as any[], reason: 'timeout' }));
vi.mock('../../lib/sse', () => ({
  async *streamChat(request: any) {
    sent.requests.push(request);
    if (sent.reason.startsWith('draft')) {
      yield { data: JSON.stringify({ reply_preview: 'r'.repeat(32),
        choices: [{ delta: { content: '**Connected sources** private' }, finish_reason: null }] }) };
      if (sent.reason === 'draft') yield { data: '{"choices":[{"delta":{},"finish_reason":"stop"}]}' };
      return;
    }
    if (sent.reason === 'github') {
      yield { data: JSON.stringify({ skill_preview: 'x'.repeat(32),
        choices: [{ delta: { content: '**GitHub preview**' }, finish_reason: null }] }) };
      yield { data: '{"choices":[{"delta":{},"finish_reason":"stop"}]}' };
      return;
    }
    if (sent.requests.length === 1) {
      yield { event: 'request_interrupted', data: JSON.stringify({ reason: sent.reason }) };
    }
    yield { data: '{"choices":[{"delta":{"content":"Response"},"finish_reason":"stop"}]}' };
  },
  async *streamResearch() { /* not used */ },
}));
vi.mock('../../lib/api', () => ({
  fetchSavings: vi.fn(async () => ({})),
  getBase: () => '',
  authHeaders: () => ({}),
}));
vi.mock('../../hooks/useSpeech', () => ({
  useSpeech: () => ({ state: 'idle', error: null, available: false,
    startRecording: vi.fn(), stopRecording: vi.fn() }),
}));

import { useAppStore } from '../../lib/store';
import { savePendingChatRetry } from '../../lib/chat-retry';
import { InputArea } from './InputArea';

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  sent.requests.length = 0;
  sent.reason = 'timeout';
  vi.restoreAllMocks();
});

describe('chat retry control', () => {
  it.each(['draft', 'draft-cut'])('stores a reply token only with the completed response (%s)', async reason => {
    sent.reason = reason;
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'demo', modelLoading: false, deepResearch: false });
    useAppStore.getState().createConversation('demo');
    try {
      await act(async () => root.render(<InputArea />));
      for (const detail of ['Check the email and draft a reply', 'What next?']) {
        await act(async () => { window.dispatchEvent(new CustomEvent('friday:compose', { detail })); });
        await act(async () => container.querySelector<HTMLButtonElement>('[aria-label="Send message"]')!.click());
      }
      const messages = useAppStore.getState().messages;
      expect(messages[messages.length - 1]?.replyPreview).toBe(reason === 'draft' ? 'r'.repeat(32) : undefined);
      expect(JSON.stringify(sent.requests[1])).not.toContain('private');
      expect(sent.requests[1].max_tokens).toBeUndefined();
      expect(JSON.stringify(sent.requests[1])).not.toContain('r'.repeat(32));
    } finally {
      await act(async () => root.unmount());
      container.remove();
    }
  });

  it('keeps the server review token with the completed GitHub preview', async () => {
    sent.reason = 'github';
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'demo', modelLoading: false, deepResearch: false });
    useAppStore.getState().createConversation('demo');
    try {
      await act(async () => root.render(<InputArea />));
      await act(async () => {
        window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'https://github.com/example/demo' }));
      });
      await act(async () => container.querySelector<HTMLButtonElement>('[aria-label="Send message"]')!.click());
      const messages = useAppStore.getState().messages;
      expect(messages[messages.length - 1].skillPreview).toBe('x'.repeat(32));
      expect(sent.requests).toHaveLength(1);
    } finally {
      await act(async () => root.unmount());
      container.remove();
    }
  });

  it.each(['timeout', 'step_limit', 'unverified_action'])('retains the retry after %s', async (reason) => {
    sent.reason = reason;
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'cloud-model', modelLoading: false, deepResearch: false });
    await act(async () => root.render(<InputArea />));
    await act(async () => {
      window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'Save my task' }));
    });
    await act(async () => {
      (container.querySelector('[aria-label="Send message"]') as HTMLButtonElement).click();
    });
    const retry = [...container.querySelectorAll('button')].find((button) => button.textContent?.includes('Retry request'));
    expect(retry).toBeDefined();
    await act(async () => retry!.click());
    expect(sent.requests).toHaveLength(2);
    expect(sent.requests[1].request_id).toBe(sent.requests[0].request_id);
    expect(sent.requests[1].messages).toEqual(sent.requests[0].messages);
    expect(sent.requests[0].messages.at(-1).timestamp_ms).toBeGreaterThan(0);
    expect(typeof sent.requests[0].conversation_id).toBe('string');
    expect(sent.requests[1].conversation_id).toBe(sent.requests[0].conversation_id);
    expect([...container.querySelectorAll('button')].some((button) => button.textContent?.includes('Retry request'))).toBe(false);
    await act(async () => root.unmount());
    container.remove();
  });

  it('explicitly retries with the selected model and preserves the request identity', async () => {
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'primary', modelLoading: false, deepResearch: false });
    await act(async () => root.render(<InputArea />));
    await act(async () => window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'Research' })));
    await act(async () => {
      (container.querySelector('[aria-label="Send message"]') as HTMLButtonElement).click();
    });
    await act(async () => useAppStore.setState({ selectedModel: 'fallback' }));
    const button = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('Retry using fallback'));
    expect(button).toBeDefined();
    await act(async () => button!.click());
    expect(sent.requests[1].model).toBe('fallback');
    expect(sent.requests[1].request_id).toBe(sent.requests[0].request_id);
    expect(sent.requests[1].messages).toEqual(sent.requests[0].messages);
    await act(async () => root.unmount());
    container.remove();
  });

  it('does not send a retry that expired while the composer stayed open', async () => {
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const clock = vi.spyOn(Date, 'now').mockReturnValue(1_000);
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'cloud-model', modelLoading: false, deepResearch: false });
    await act(async () => root.render(<InputArea />));
    await act(async () => window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'Research' })));
    await act(async () => {
      (container.querySelector('[aria-label="Send message"]') as HTMLButtonElement).click();
    });
    const button = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('Retry request'));
    expect(button).toBeDefined();
    clock.mockReturnValue(1_000 + 24 * 60 * 60 * 1000);
    await act(async () => button!.click());
    expect(sent.requests).toHaveLength(1);
    expect([...container.querySelectorAll('button')].some((b) => b.textContent?.includes('Retry request'))).toBe(false);
    await act(async () => root.unmount());
    container.remove();
  });

  it('keeps pre-upgrade retry records on their legacy request scope', async () => {
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    useAppStore.setState({ selectedModel: 'cloud-model', modelLoading: false, deepResearch: false });
    const conversationId = useAppStore.getState().createConversation('cloud-model');
    savePendingChatRetry({
      conversationId, requestId: 'legacy-request', content: 'Research', model: 'cloud-model',
      messages: [{ role: 'user', content: 'Research' }], temperature: 0.7, maxTokens: 1024,
    });
    await act(async () => root.render(<InputArea />));
    const button = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('Retry request'));
    expect(button).toBeDefined();
    await act(async () => button!.click());
    expect(sent.requests[0].request_id).toBe('legacy-request');
    expect(sent.requests[0].max_tokens).toBe(1024);
    expect(sent.requests[0].conversation_id).toBeUndefined();
    await act(async () => root.unmount());
    container.remove();
  });
});
