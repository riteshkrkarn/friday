// New browser profiles use Friday keys. Keep using an existing record in place
// so old installations and new builds share the same chats and credentials.
export function storageKey(name: string): string {
  const current = 'friday-' + name;
  const legacy = 'openjarvis-' + name;
  try {
    if (localStorage.getItem(current) === null && localStorage.getItem(legacy) !== null) {
      return legacy;
    }
  } catch {
    // Storage can be disabled during setup or in a private browser.
  }
  return current;
}
