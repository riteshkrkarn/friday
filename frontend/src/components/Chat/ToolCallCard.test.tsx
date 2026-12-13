// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { ToolCallCard } from './ToolCallCard';
import type { ToolCallInfo } from '../../types';

describe('ToolCallCard details', () => {
  it('only offers expansion when arguments or a result are available', async () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    const call: ToolCallInfo = { id: '1', tool: 'web_search', arguments: '', status: 'running' };

    await act(async () => root.render(<ToolCallCard toolCall={call} />));
    expect(container.querySelector('button')).toBeNull();
    expect(container.textContent).toContain('running');

    await act(async () => root.render(<ToolCallCard toolCall={{ ...call, status: 'success', result: '  ' }} />));
    expect(container.querySelector('button')).toBeNull();
    expect(container.textContent).toContain('success');

    await act(async () => root.render(<ToolCallCard toolCall={{ ...call, status: 'error', result: 'Search failed' }} />));
    const button = container.querySelector('button')!;
    expect(button.getAttribute('aria-expanded')).toBe('false');
    await act(async () => button.click());
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(container.textContent).toContain('Search failed');

    await act(async () => root.render(<ToolCallCard toolCall={{ ...call, arguments: '{"query":"Friday"}' }} />));
    expect(container.textContent).toContain('Friday');
    await act(async () => root.render(<ToolCallCard toolCall={call} />));
    expect(container.querySelector('button')).toBeNull();
    expect(container.querySelector('pre')).toBeNull();

    await act(async () => root.unmount());
    container.remove();
  });
});
