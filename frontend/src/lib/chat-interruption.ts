/** Preserve partial output and clearly report that the request was interrupted. */
export function interruptedChatMessage(content: string, stopped: boolean, research: boolean): string {
  const status = stopped ? 'Generation stopped.' : 'The connection was interrupted.';
  const detail = research
    ? 'The research response may be incomplete.'
    : 'An action already started may still finish. Check your results before retrying.';
  return [content.trim(), `${status} ${detail}`].filter(Boolean).join('\n\n');
}
