// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { apiFetch } from '../../lib/api';
import { SuggestionNotice } from './SuggestionNotice';

vi.mock('../../lib/api', () => ({ apiFetch: vi.fn() }));

it('renders just a count and respects hide for the rest of the server day', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  localStorage.clear();
  const node = document.createElement('div');
  const root = createRoot(node);
  const review = vi.fn();
  let day = '2026-12-01';
  vi.mocked(apiFetch).mockImplementation(async () =>
    new Response(JSON.stringify({ day, count: 2, title: 'Private title' })));
  try {
    await act(async () => root.render(<SuggestionNotice review={review} />));
    expect(apiFetch).toHaveBeenCalledWith('/v1/repetitions/assistance?summary=true');
    expect(node.textContent).toContain('Review 2 suggestions');
    expect(node.textContent).not.toContain('Private title');
    await act(async () => node.querySelectorAll('button')[1].click());
    await act(async () => root.render(null));
    await act(async () => root.render(<SuggestionNotice review={review} />));
    expect(node.textContent).toBe('');
    expect(review).not.toHaveBeenCalled();
    day = '2026-12-02';
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    await act(async () => node.querySelector('button')!.click());
    expect(review).toHaveBeenCalledTimes(1);
  } finally {
    await act(async () => root.unmount());
    localStorage.clear();
    vi.unstubAllGlobals();
  }
});
