// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('./api', () => ({
  getBase: () => '',
  authHeaders: (headers: Record<string, string>) => headers,
}));
vi.mock('./timezone', () => ({ timeZoneHeaders: () => ({}) }));

import { streamChat } from './sse';

afterEach(() => vi.unstubAllGlobals());

describe('chat event stream', () => {
  it('sends the supplied request identity to the chat API', async () => {
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('data: [DONE]\n\n'));
        controller.close();
      },
    });
    const fetchMock = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(body, { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    for await (const _event of streamChat({
      model: 'test', messages: [{ role: 'user', content: 'Save my task' }],
      stream: true, request_id: 'request-1',
    })) { /* consume */ }
    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toMatchObject({
      request_id: 'request-1',
      messages: [{ role: 'user', content: 'Save my task' }],
    });
  });

  it('retains event names and data when a frame crosses network chunks', async () => {
    const encoder = new TextEncoder();
    const chunks = [
      'event: tool_call_',
      'end\r\ndata: {"success":',
      'true}\r\n\r\nevent: tool_result\ndata: first\ndata: second\n\n',
      'data: [DONE]\n\n',
    ];
    const body = new ReadableStream({
      start(controller) {
        chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
        controller.close();
      },
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 200 })));
    const events = [];
    for await (const event of streamChat({ model: 'test', messages: [], stream: true })) {
      events.push(event);
    }
    expect(events).toEqual([
      { event: 'tool_call_end', data: '{"success":true}' },
      { event: 'tool_result', data: 'first\nsecond' },
    ]);
  });

  it('dispatches the last frame when the stream closes without a blank line', async () => {
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('event: tool_result\ndata: done'));
        controller.close();
      },
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 200 })));
    const events = streamChat({ model: 'test', messages: [], stream: true });
    expect(await events.next()).toEqual({
      done: false,
      value: { event: 'tool_result', data: 'done' },
    });
    await expect(events.next()).rejects.toThrow('Chat stream ended before completion');
  });

  it('reports a silently truncated stream after delivering partial content', async () => {
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('data: {"choices":[{"delta":{"content":"Working"}}]}\n\n'));
        controller.close();
      },
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 200 })));
    const events = streamChat({ model: 'test', messages: [], stream: true });
    expect((await events.next()).value?.data).toContain('Working');
    await expect(events.next()).rejects.toThrow('Chat stream ended before completion');
  });
});
