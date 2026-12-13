/** A retry reuses the original model input and operation identity. */
export interface PendingChatRetry {
  conversationId: string;
  requestId: string;
  content: string;
  model: string;
  messages: Array<{ role: string; content: string }>;
  temperature: number;
  maxTokens: number;
}

const keyFor = (conversationId: string) => `friday:chat-retry:${conversationId}`;

export function savePendingChatRetry(pending: PendingChatRetry): void {
  try {
    sessionStorage.setItem(keyFor(pending.conversationId), JSON.stringify(pending));
  } catch {
    // In-memory retry remains available when browser storage is unavailable.
  }
}

export function readPendingChatRetry(conversationId: string): PendingChatRetry | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(keyFor(conversationId)) || 'null');
    if (!value || typeof value !== 'object') return null;
    const p = value as PendingChatRetry;
    if (p.conversationId !== conversationId || typeof p.requestId !== 'string' ||
        !/^[A-Za-z0-9._:-]{1,128}$/.test(p.requestId) ||
        typeof p.content !== 'string' || typeof p.model !== 'string' ||
        typeof p.temperature !== 'number' || typeof p.maxTokens !== 'number' ||
        !Array.isArray(p.messages) || !p.messages.every((m) =>
          m && typeof m.role === 'string' && typeof m.content === 'string')) return null;
    return p;
  } catch {
    return null;
  }
}

export function clearPendingChatRetry(conversationId: string): void {
  try {
    sessionStorage.removeItem(keyFor(conversationId));
  } catch {
    // Storage can be unavailable in private or embedded browsing contexts.
  }
}
