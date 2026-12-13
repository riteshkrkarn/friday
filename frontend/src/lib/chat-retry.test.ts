// @vitest-environment happy-dom
import { afterEach, describe, expect, it } from 'vitest';
import { clearPendingChatRetry, readPendingChatRetry, savePendingChatRetry } from './chat-retry';

afterEach(() => sessionStorage.clear());

describe('interrupted chat retry', () => {
  it('preserves the original request and operation identity for its conversation', () => {
    const pending = {
      conversationId: 'chat-1', requestId: 'request-1', content: 'Save my task',
      model: 'cloud-model', messages: [{ role: 'user', content: 'Save my task' }],
      temperature: 0.7, maxTokens: 1024,
    };
    savePendingChatRetry(pending);
    expect(readPendingChatRetry('chat-1')).toEqual(pending);
    expect(readPendingChatRetry('chat-2')).toBeNull();
    clearPendingChatRetry('chat-1');
    expect(readPendingChatRetry('chat-1')).toBeNull();
  });

  it('ignores malformed pending requests', () => {
    sessionStorage.setItem('friday:chat-retry:chat-1', '{"conversationId":"chat-1"}');
    expect(readPendingChatRetry('chat-1')).toBeNull();
  });
});
