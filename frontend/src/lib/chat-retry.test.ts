// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearPendingChatRetry, readPendingChatRetry, savePendingChatRetry } from './chat-retry';
import { useAppStore } from './store';

afterEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); });

describe('interrupted chat retry', () => {
  it('preserves the original request and operation identity for its conversation', () => {
    const pending = {
      conversationId: 'chat-1', requestId: 'request-1', content: 'Save my task',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Save my task' }],
      temperature: 0.7, maxTokens: 1024,
    };
    savePendingChatRetry(pending);
    sessionStorage.clear(); // A newly opened desktop/browser session still has the retry.
    expect(readPendingChatRetry('chat-1')).toMatchObject(pending);
    expect(readPendingChatRetry('chat-2')).toBeNull();
    clearPendingChatRetry('chat-1');
    expect(readPendingChatRetry('chat-1')).toBeNull();
  });

  it('ignores malformed pending requests', () => {
    sessionStorage.setItem('friday:chat-retry:chat-1', '{"conversationId":"chat-1"}');
    expect(readPendingChatRetry('chat-1')).toBeNull();
  });

  it('expires durable retries after a day', () => {
    const clock = vi.spyOn(Date, 'now').mockReturnValue(1_000);
    const pending = {
      conversationId: 'chat-1', requestId: 'request-1', content: 'Research',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Research' }],
      temperature: 0.7, maxTokens: 1024,
    };
    savePendingChatRetry(pending);
    clock.mockReturnValue(1_000 + 24 * 60 * 60 * 1000);
    expect(readPendingChatRetry('chat-1')).toBeNull();
    expect(localStorage.getItem('friday:chat-retry:chat-1')).toBeNull();
  });

  it('does not extend the original deadline when a request is retried', () => {
    const clock = vi.spyOn(Date, 'now').mockReturnValue(1_000);
    const pending = {
      conversationId: 'chat-1', requestId: 'request-1', content: 'Research',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Research' }],
      temperature: 0.7, maxTokens: 1024,
    };
    const saved = savePendingChatRetry(pending)!;
    clock.mockReturnValue(1_000 + 12 * 60 * 60 * 1000);
    const retried = savePendingChatRetry({ ...saved, model: 'fallback' })!;
    expect(retried.expiresAt).toBe(saved.expiresAt);
    clock.mockReturnValue(1_000 + 24 * 60 * 60 * 1000);
    expect(savePendingChatRetry(retried)).toBeNull();
    expect(readPendingChatRetry('chat-1')).toBeNull();
  });

  it('expires session-only retries and bounds legacy session entries', () => {
    const clock = vi.spyOn(Date, 'now').mockReturnValue(1_000);
    const pending = {
      conversationId: 'chat-1', requestId: 'request-1', content: 'Research',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Research' }],
      temperature: 0.7, maxTokens: 1024,
    };
    sessionStorage.setItem('friday:chat-retry:chat-1', JSON.stringify(pending));
    expect(readPendingChatRetry('chat-1')).toMatchObject(pending);
    clock.mockReturnValue(1_000 + 24 * 60 * 60 * 1000);
    expect(readPendingChatRetry('chat-1')).toBeNull();
    expect(sessionStorage.getItem('friday:chat-retry:chat-1')).toBeNull();
  });

  it('clears the pending request when its conversation is deleted', () => {
    const id = useAppStore.getState().createConversation('cloud-model');
    savePendingChatRetry({
      conversationId: id, requestId: 'request-1', content: 'Research',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Research' }],
      temperature: 0.7, maxTokens: 1024,
    });
    useAppStore.getState().deleteConversation(id);
    expect(readPendingChatRetry(id)).toBeNull();
    expect(localStorage.getItem(`friday:chat-retry:${id}`)).toBeNull();
  });
});
