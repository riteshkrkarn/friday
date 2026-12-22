// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '../../lib/api';
import { reviewText, type PlanReview, type ReviewItem } from '../../lib/plan-review';
import { MessageBubble } from './MessageBubble';

vi.mock('../../lib/api', () => ({ apiFetch: vi.fn() }));
vi.mock('./SpeakMessageButton', () => ({
  SpeakMessageButton: ({ content }: { content: string }) => <button data-speech={content}>Read</button>,
}));
vi.mock('./RouteStrip', () => ({ RouteStrip: () => <span>Route diagnostics</span> }));

const day = '2026-12-23';
const lab: ReviewItem = {
  id: '111111111111', title: 'Lab [draft] <A>', due: day, status: 'open', day, omitted: null,
};
const reading: ReviewItem = {
  ...lab, id: '222222222222', title: 'Reading', due: null, status: 'in_progress',
};
const plan: PlanReview = {
  kind: 'plan', start: day, end: day, limit: 2, window: '30 minutes', daily_caps: {},
  sessions: [lab, reading], omitted: [], portfolio: [], projects_only: false,
  can_save: true, revision: false,
};
const revision: PlanReview = {
  ...plan, revision: true, sessions: [lab], limit: 1,
  omitted: [{ ...reading, day: null, omitted: 'capacity' }],
};

let host: HTMLDivElement;
let root: Root;
const request = vi.mocked(apiFetch);
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  request.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function render(review?: PlanReview, interrupted = false, latest = true) {
  const message = {
    id: 'answer', timestamp: 0, role: 'assistant' as const, content: 'Full review ' + lab.id,
    review, interrupted,
  };
  await act(async () => root.render(
    <MemoryRouter>
      <MessageBubble message={message} latest={latest} previousReview={plan} />
    </MemoryRouter>,
  ));
}

async function click(label: string) {
  const button = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.trim() === label);
  expect(button, label).toBeDefined();
  await act(async () => { button!.click(); });
}

describe('verified plan in Chat', () => {
  it('leads with a literal task link and reasons, keeping the full record out of Copy', async () => {
    const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    await render(plan);
    const first = host.querySelector('h3 a')!;
    expect(first.textContent).toBe(lab.title);
    expect(first.getAttribute('href')).toBe('/today#item-' + lab.id);
    expect(host.querySelector('ol')?.textContent).toContain('earliest deadline');
    expect(host.querySelector('ol')?.textContent).toContain('Already in progress');
    expect(host.textContent).toContain('30 minutes');
    const details = host.querySelector('details')!;
    expect(details.open).toBe(false);
    expect(details.textContent).toContain(lab.id);
    expect(details.textContent).toContain('Route diagnostics');
    await click('Copy');
    expect(copy).toHaveBeenCalledWith(reviewText(plan));
    expect(copy.mock.calls[0][0]).not.toContain(lab.id);
  });

  it('explains which task was dropped and does not change records', async () => {
    await render(revision);
    expect(host.textContent).toContain('2 → 1 session');
    expect(host.querySelector('.plan-other')?.textContent).toContain('Reading');
    expect(host.textContent).toContain('Previously included · Session limit reached');
    expect(host.textContent).toContain('earliest deadline');
    expect(reviewText(revision, plan)).toContain('1 removed from plan');
    expect(host.querySelector('[data-speech]')?.getAttribute('data-speech')).toBe(reviewText(revision, plan));
    expect(host.textContent).toContain('No changes made');
    expect(request).not.toHaveBeenCalled();
  });

  it('shows date changes, blocked days and portfolio work in a weekly review', async () => {
    await render({
      ...plan, kind: 'weekly', revision: true, end: '2026-12-29', daily_caps: { [day]: 0 },
      sessions: [{ ...reading, day: '2026-12-24' }],
      omitted: [{ ...lab, omitted: 'unavailable', day: null }],
      portfolio: [{ ...reading, id: '333333333333', day: null, title: 'Demo', status: 'done' }],
    });
    expect(host.textContent).toContain('No work on Dec 23');
    expect(host.textContent).toContain('Moved from Dec 23');
    expect(host.textContent).toContain('No session available by Dec 23');
    expect(host.textContent).toContain('Portfolio updates');
    await click('Save limit as a preference');
    expect(host.textContent).toContain('I prefer 2 sessions per week.');
    expect(request).not.toHaveBeenCalled();
  });

  it('requires confirmation of the exact preference and supports cancel', async () => {
    await render(revision);
    const text = 'I prefer 1 session per day.';
    await click('Save limit as a preference');
    expect(host.textContent).toContain(text);
    await click('Cancel');
    expect(request).not.toHaveBeenCalled();
    await click('Save limit as a preference');
    request.mockResolvedValue(new Response(JSON.stringify({
      text, kind: 'preference', confirmed: 1, shared: 0, valid_until: null,
    })));
    await click('Save privately');
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith('/v1/personal-memory', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ text, kind: 'preference' }),
    }));
    expect(host.textContent).toContain('Saved privately');
  });

  it('does not claim a save on a mismatched receipt or offer actions on old turns', async () => {
    await render(plan);
    await click('Save limit as a preference');
    request.mockResolvedValue(new Response(JSON.stringify({
      text: 'Other', kind: 'preference', confirmed: true, shared: false, valid_until: null,
    })));
    await click('Save privately');
    expect(host.querySelector('[role="alert"]')?.textContent).toContain('couldn’t confirm');
    await render(plan, false, false);
    expect(host.querySelector('.plan-actions')).toBeNull();
    await render({ ...plan, can_save: false });
    expect(host.textContent).not.toContain('Save limit');
  });

  it('leaves incomplete, untrusted and legacy messages in their original form', async () => {
    for (const review of [undefined, { ...plan, sessions: [lab, lab] },
      { ...plan, sessions: [{ ...lab, id: '../other' }] }, { ...plan, end: '2026-02-30' }]) {
      await render(review);
      expect(host.querySelector('article')).toBeNull();
      expect(host.textContent).toContain('Full review');
    }
    await render(plan, true);
    expect(host.querySelector('article')).toBeNull();
  });
});
