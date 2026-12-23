// @vitest-environment happy-dom
import { afterEach, expect, it } from 'vitest';
import { storageKey } from './storage-key';
import { parseDeepLink } from './deep-link';

afterEach(() => localStorage.clear());

it('uses Friday for new profiles and preserves existing chats and settings', () => {
  for (const item of ['conversations', 'settings', 'optin']) {
    expect(storageKey(item)).toBe('friday-' + item);
    localStorage.setItem('openjarvis-' + item, 'existing');
    expect(storageKey(item)).toBe('openjarvis-' + item);
    localStorage.setItem('friday-' + item, 'new');
    expect(storageKey(item)).toBe('friday-' + item);
  }
});

it('recognizes current and legacy app links', () => {
  for (const scheme of ['friday', 'openjarvis']) {
    expect(parseDeepLink(scheme + '://connector/gmail')).toEqual({ type: 'connector', id: 'gmail' });
  }
  expect(parseDeepLink('https://connector/gmail')).toBeNull();
});
