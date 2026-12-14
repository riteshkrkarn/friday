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
const RETRY_LIFETIME_MS = 24 * 60 * 60 * 1000;

export function savePendingChatRetry(pending: PendingChatRetry): void {
  try {
    localStorage.setItem(keyFor(pending.conversationId), JSON.stringify({
      pending, expiresAt: Date.now() + RETRY_LIFETIME_MS,
    }));
    sessionStorage.removeItem(keyFor(pending.conversationId));
  } catch {
    try { sessionStorage.setItem(keyFor(pending.conversationId), JSON.stringify(pending)); } catch {}
  }
}

export function readPendingChatRetry(conversationId: string): PendingChatRetry | null {
  try {
    const key = keyFor(conversationId);
    let stored: unknown = null;
    try { stored = JSON.parse(localStorage.getItem(key) || 'null'); } catch {}
    let value: unknown = null;
    if (stored && typeof stored === 'object') {
      const envelope = stored as { pending?: unknown; expiresAt?: unknown };
      if (typeof envelope.expiresAt === 'number' && Number.isFinite(envelope.expiresAt) && envelope.expiresAt > Date.now()) {
        value = envelope.pending;
      } else {
        try { localStorage.removeItem(key); } catch {}
        try { sessionStorage.removeItem(key); } catch {}
      }
    }
    if (!value) {
      try { value = JSON.parse(sessionStorage.getItem(key) || 'null'); } catch {}
    }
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
  try { localStorage.removeItem(keyFor(conversationId)); } catch {}
  try { sessionStorage.removeItem(keyFor(conversationId)); } catch {}
}
