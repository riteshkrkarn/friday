import { describe, expect, it } from 'vitest';
import { interruptedChatMessage } from './chat-interruption';

describe('interrupted chat', () => {
  it('retains partial output and warns that started actions may finish', () => {
    expect(interruptedChatMessage('Partial answer', true, false)).toBe(
      'Partial answer\n\nGeneration stopped. An action already started may still finish. Check your results before retrying.',
    );
  });

  it('reports connection errors even when partial text was received', () => {
    expect(interruptedChatMessage('Partial', false, false)).toContain('The connection was interrupted.');
  });

  it('does not claim research took an action', () => {
    expect(interruptedChatMessage('', true, true)).toBe(
      'Generation stopped. The research response may be incomplete.',
    );
  });
});
