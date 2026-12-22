// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../../lib/api';
import { MessageBubble } from './MessageBubble';

vi.mock('../../lib/api', () => ({ apiFetch: vi.fn() }));
vi.mock('./SpeakMessageButton', () => ({ SpeakMessageButton: () => null }));
vi.mock('./RouteStrip', () => ({ RouteStrip: () => null }));

const token = 'x'.repeat(32);
const path = '/v1/chat/replies/' + token;
const message = {
  id: 'answer', timestamp: 0, role: 'assistant' as const, content: '**Connected sources**',
  replyPreview: token,
};
const destination = {
  account: 'me@example.test', recipient: 'kai@example.test', subject: 'Meet <tomorrow>',
  thread: 't1', link: 'https://mail.google.com/mail/?authuser=me%40example.test#all/t1',
};
const reply = { ...destination, body: 'Can you confirm the deadline?' };
const request = vi.mocked(apiFetch);
const response = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
let host: HTMLDivElement;
let root: Root;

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
});

async function render(interrupted = false) {
  await act(async () => root.render(
    <MemoryRouter><MessageBubble message={{ ...message, interrupted }} /></MemoryRouter>,
  ));
}

const find = (label: string) => [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === label);
async function click(label: string) {
  await act(async () => find(label)!.click());
}

it('only submits the selected destination and visible edits after approval', async () => {
  request.mockResolvedValueOnce(response({ status: 'pending', can_save: true,
    options: [{ ...reply, recipient: 'other@example.test' }, reply] }));
  await render();
  const save = 'Approve & save in Gmail';
  expect(find(save)?.disabled).toBe(true);
  expect(request).toHaveBeenCalledTimes(1);
  const select = host.querySelector('select')!;
  await act(async () => {
    select.value = '1';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect(host.querySelector('dd')?.textContent).toBe(destination.account);
  expect(host.querySelector('a')?.href).toBe(destination.link);
  expect(host.querySelector('tomorrow')).toBeNull();
  const text = host.querySelector('textarea')!;
  const body = 'Thanks! Can you confirm?';
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(text, body);
    text.dispatchEvent(new Event('input', { bubbles: true }));
  });
  for (const i of ['0', '1']) {
    await act(async () => {
      select.value = i;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(host.querySelector('textarea')?.value).toBe(i === '1' ? body : reply.body);
  }
  request.mockResolvedValueOnce(response({ status: 'saved', can_save: true, options: [{ ...reply, body }] }));
  await click(save);
  expect(request.mock.calls[1][0]).toBe(path);
  expect(JSON.parse(request.mock.calls[1][1]!.body as string)).toEqual({
    approved: true, index: 1, action: 'save', destination, body,
  });
  expect(host.textContent).toContain('Saved in Gmail Drafts');
  expect(find(save)).toBeUndefined();
  expect(host.querySelector('textarea')).toBeNull();
});

it('never loads an interrupted preview and allows discard without Gmail write access', async () => {
  await render(true);
  expect(request).not.toHaveBeenCalled();
  request.mockResolvedValueOnce(response({ status: 'pending', can_save: false, options: [reply] }));
  await render();
  expect(find('Approve & save in Gmail')).toBeUndefined();
  expect(find('Approve locally')).toBeDefined();
  request.mockResolvedValueOnce(response({ status: 'discarded' }));
  await click('Discard');
  expect(request.mock.calls[1][1]?.method).toBe('DELETE');
  expect(host.textContent).toContain('Draft discarded');
  expect(host.textContent).not.toContain(destination.recipient);
});

it('recovers an uncertain save with a read only status check', async () => {
  request.mockResolvedValueOnce(response({ status: 'pending', can_save: true, options: [reply] }));
  await render();
  request.mockRejectedValueOnce(new TypeError('interrupted'));
  await click('Approve & save in Gmail');
  expect(find('Approve & save in Gmail')).toBeUndefined();
  request.mockResolvedValueOnce(response({ status: 'unknown', options: [reply] }));
  await click('Check status');
  expect(host.textContent).toContain('Save unconfirmed');
  expect(request.mock.calls.map(([,init]) => init?.method ?? 'GET')).toEqual(['GET', 'POST', 'GET']);
});
