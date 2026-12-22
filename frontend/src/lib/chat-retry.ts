/** A retry reuses the original model input and operation identity. */
export interface PendingChatRetry {
  conversationId: string;
  requestId: string;
  content: string;
  model: string;
  messages: Array<{ role: string; content: string; timestamp_ms?: number }>;
  temperature: number;
  maxTokens: number;
  expiresAt?: number;
  conversationScoped?: boolean;
}

const keyFor = (conversationId: string) => `friday:chat-retry:${conversationId}`;
const RETRY_LIFETIME_MS = 24 * 60 * 60 * 1000;

export function savePendingChatRetry(pending: PendingChatRetry): PendingChatRetry | null {
  const key = keyFor(pending.conversationId);
  let expiresAt = pending.expiresAt;
  if (typeof expiresAt !== 'number' || !Number.isFinite(expiresAt)) {
    for (const name of ['localStorage', 'sessionStorage'] as const) {
      try {
        const storage = globalThis[name];
        const existing = JSON.parse(storage.getItem(key) || 'null');
        if (existing?.pending?.requestId === pending.requestId && typeof existing.expiresAt === 'number') {
          expiresAt = existing.expiresAt;
          break;
        }
      } catch { /* Storage may be unavailable or contain old data. */ }
    }
  }
  if (typeof expiresAt !== 'number' || !Number.isFinite(expiresAt)) expiresAt = Date.now() + RETRY_LIFETIME_MS;
  if (expiresAt <= Date.now()) {
    clearPendingChatRetry(pending.conversationId);
    return null;
  }
  const saved = { ...pending, expiresAt };
  const envelope = JSON.stringify({ pending: saved, expiresAt });
  try {
    localStorage.setItem(key, envelope);
    sessionStorage.removeItem(key);
  } catch {
    try { sessionStorage.setItem(key, envelope); } catch {}
  }
  return saved;
}

export function readPendingChatRetry(conversationId: string): PendingChatRetry | null {
  try {
    const key = keyFor(conversationId);
    let stored: unknown = null;
    try { stored = JSON.parse(localStorage.getItem(key) || 'null'); } catch {}
    let value: unknown = null;
    let expiry: number | undefined;
    if (stored && typeof stored === 'object') {
      const envelope = stored as { pending?: unknown; expiresAt?: unknown };
      if (typeof envelope.expiresAt === 'number' && Number.isFinite(envelope.expiresAt) && envelope.expiresAt > Date.now()) {
        value = envelope.pending;
        expiry = envelope.expiresAt;
      } else {
        try { localStorage.removeItem(key); } catch {}
        try { sessionStorage.removeItem(key); } catch {}
      }
    }
    if (!value) {
      try {
        const sessionValue = JSON.parse(sessionStorage.getItem(key) || 'null');
        if (sessionValue && typeof sessionValue === 'object' && 'pending' in sessionValue) {
          if (typeof sessionValue.expiresAt === 'number' && Number.isFinite(sessionValue.expiresAt)
              && sessionValue.expiresAt > Date.now()) {
            value = sessionValue.pending;
            expiry = sessionValue.expiresAt;
          } else {
            sessionStorage.removeItem(key);
          }
        } else if (sessionValue) {
          // Older versions kept unwrapped session-only retries. Give them a
          // bounded lifetime once, rather than renewing it on every read.
          expiry = Date.now() + RETRY_LIFETIME_MS;
          value = sessionValue;
          sessionStorage.setItem(key, JSON.stringify({ pending: value, expiresAt: expiry }));
        }
      } catch {}
    }
    if (!value || typeof value !== 'object') return null;
    const p = value as PendingChatRetry;
    if (p.conversationId !== conversationId || typeof p.requestId !== 'string' ||
        !/^[A-Za-z0-9._:-]{1,128}$/.test(p.requestId) ||
        typeof p.content !== 'string' || typeof p.model !== 'string' ||
        typeof p.temperature !== 'number' || typeof p.maxTokens !== 'number' ||
        (p.conversationScoped !== undefined && typeof p.conversationScoped !== 'boolean') ||
        !Array.isArray(p.messages) || !p.messages.every((m) =>
          m && typeof m.role === 'string' && typeof m.content === 'string')) return null;
    const pendingExpiry = typeof p.expiresAt === 'number' && Number.isFinite(p.expiresAt)
      ? p.expiresAt : expiry;
    if (typeof pendingExpiry !== 'number' || pendingExpiry <= Date.now()) {
      clearPendingChatRetry(conversationId);
      return null;
    }
    return { ...p, expiresAt: Math.min(pendingExpiry, expiry ?? pendingExpiry) };
  } catch {
    return null;
  }
}

export function clearPendingChatRetry(conversationId: string): void {
  try { localStorage.removeItem(keyFor(conversationId)); } catch {}
  try { sessionStorage.removeItem(keyFor(conversationId)); } catch {}
}
