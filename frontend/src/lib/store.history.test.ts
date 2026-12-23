// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const key = 'friday-conversations';
const savedChat = {
  id: 'first', title: 'Project brief', createdAt: 1, updatedAt: 2, model: 'test',
  messages: [{ id: 'msg', role: 'user', content: 'Start here', timestamp: 2 }],
};

async function reload() {
  vi.resetModules();
  return (await import('./store')).useAppStore;
}

beforeEach(() => {
  localStorage.setItem(key, JSON.stringify({
    version: 1, conversations: { first: savedChat }, activeId: 'first',
  }));
});
afterEach(() => localStorage.clear());

describe('sidebar history', () => {
  it('pins an older chat without changing its activity or selection and persists across reloads', async () => {
    const store = await reload();
    const next = store.getState().createConversation();
    store.getState().togglePin('first');
    store.getState().renameConversation('first', 'New brief');
    const restored = await reload();
    expect(restored.getState().activeId).toBe(next);
    expect(restored.getState().conversations[1]).toMatchObject({
      ...savedChat, title: 'New brief', pinnedAt: expect.any(Number),
    });
    restored.getState().togglePin('first');
    expect((await reload()).getState().conversations[1].pinnedAt).toBeUndefined();
  });

  it('keeps all chats and pins when a project is removed', async () => {
    const store = await reload();
    const project = store.getState().createProject('Launch', 'first');
    store.getState().togglePin('first');
    const next = store.getState().createConversation('test', project);
    store.getState().renameProject(project, 'Launch week');
    const restored = await reload();
    expect(restored.getState().projects).toEqual([{ id: project, name: 'Launch week' }]);
    expect(restored.getState().conversations.every(c => c.projectId === project)).toBe(true);
    restored.getState().removeProject(project);
    const state = (await reload()).getState();
    expect(state.activeId).toBe(next);
    expect(state.projects).toEqual([]);
    expect(state.conversations).toHaveLength(2);
    expect(state.conversations.every(c => c.projectId == null)).toBe(true);
    expect(state.conversations[1]).toMatchObject({ ...savedChat, pinnedAt: expect.any(Number) });
  });

  it('organizes older profiles in place and never assigns a missing project', async () => {
    localStorage.setItem('openjarvis-conversations', localStorage.getItem(key)!);
    localStorage.removeItem(key);
    const store = await reload();
    const project = store.getState().createProject('Notes');
    store.getState().moveConversation('first', project);
    store.getState().moveConversation('first', 'missing');
    expect(store.getState().conversations[0].projectId).toBe(project);
    store.getState().moveConversation('first');
    expect((await reload()).getState().conversations[0]).toEqual(savedChat);
    expect(localStorage.getItem(key)).toBeNull();
  });
});
