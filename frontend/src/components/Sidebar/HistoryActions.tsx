import { useState, useSyncExternalStore, type ReactNode } from 'react';
import { Menu } from '@base-ui/react/menu';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { useAppStore } from '../../lib/store';
import type { ChatProject, Conversation } from '../../types';

export type HistoryAction =
  | { kind: 'newProject' }
  | { kind: 'removeProject' | 'renameProject'; project: ChatProject }
  | { kind: 'delete' | 'move' | 'rename'; chat: Conversation };

const compact = '(max-width: 519px)';

function watchWidth(onChange: () => void) {
  const media = window.matchMedia(compact);
  media.addEventListener('change', onChange);
  return () => media.removeEventListener('change', onChange);
}

export function SidebarPopup({ children }: { children: ReactNode }) {
  const narrow = useSyncExternalStore(watchWidth, () => window.matchMedia(compact).matches);
  return (
    <Menu.Portal>
      <Menu.Positioner className="z-50" side={narrow ? 'bottom' : 'right'}
        align={narrow ? 'end' : 'start'} sideOffset={6} collisionPadding={8}>
        <Menu.Popup className="tn-sidebar-popup">{children}</Menu.Popup>
      </Menu.Positioner>
    </Menu.Portal>
  );
}

const titles = {
  newProject: 'New project',
  renameProject: 'Rename project',
  removeProject: 'Delete project?',
  delete: 'Delete chat?',
  move: 'Move to project',
  rename: 'Rename chat',
};

interface DialogProps {
  action: HistoryAction;
  onClose: () => void;
  onBrowse: (id?: string) => void;
}

export function HistoryDialog({ action, onClose, onBrowse }: DialogProps) {
  const { kind } = action;
  const projects = useAppStore(s => s.projects);
  const stream = useAppStore(s => s.streamState);
  const [name, setName] = useState(kind === 'rename' ? action.chat.title : kind === 'renameProject' ? action.project.name : '');
  const [target, setTarget] = useState(kind === 'move' ? action.chat.projectId ?? (projects.length ? projects[0].id : 'new') : '');
  const removing = kind === 'delete' || kind === 'removeProject';
  const naming = !removing && (kind !== 'move' || target === 'new');
  const duplicate = naming && kind !== 'rename' && projects.some(p =>
    (kind !== 'renameProject' || p.id !== action.project.id) && p.name.toLowerCase() === name.trim().toLowerCase(),
  );
  const busy = kind === 'delete' && stream.isStreaming && stream.conversationId === action.chat.id;
  const disabled = busy || duplicate || (naming && !name.trim()) || (kind === 'move' && target === (action.chat.projectId ?? ''));
  const label = kind === 'rename' ? 'Chat title' : 'Project name';
  const [error, setError] = useState('');

  function submit() {
    if (disabled) return;
    const store = useAppStore.getState();
    try {
      switch (action.kind) {
        case 'delete': store.deleteConversation(action.chat.id); break;
        case 'rename': store.renameConversation(action.chat.id, name); break;
        case 'newProject': onBrowse(store.createProject(name)); break;
        case 'renameProject': store.renameProject(action.project.id, name); break;
        case 'removeProject': store.removeProject(action.project.id); onBrowse(); break;
        case 'move':
          if (target === 'new') onBrowse(store.createProject(name, action.chat.id));
          else {
            store.moveConversation(action.chat.id, target || undefined);
            onBrowse(target || undefined);
          }
          break;
      }
      onClose();
    } catch {
      setError('Could not save changes. Check your browser storage and try again.');
    }
  }

  return (
    <Dialog open onOpenChange={open => { if (!open) onClose(); }}>
      <DialogContent className="tn-history-dialog" showCloseButton={false}>
        <form className="grid gap-4 min-w-0" onSubmit={e => { e.preventDefault(); submit(); }}>
          <DialogTitle>{titles[kind]}</DialogTitle>
          {kind === 'removeProject' && (
            <DialogDescription>Remove “{action.project.name}” from Projects? Its chats will stay in your history.</DialogDescription>
          )}
          {kind === 'delete' && (
            <DialogDescription>“{action.chat.title}” will be permanently removed from this browser.</DialogDescription>
          )}
          {kind === 'newProject' && (
            <DialogDescription>Group related chats in this browser. You can move existing chats here from their ••• menu.</DialogDescription>
          )}
          {kind === 'move' && (
            <label className="grid gap-1.5 min-w-0">
              Destination
              <select className="tn-select w-full min-w-0" value={target} onChange={e => setTarget(e.target.value)}>
                <option value="">No project</option>
                {projects.map(p => <option value={p.id} key={p.id}>{p.name}</option>)}
                <option value="new">New project…</option>
              </select>
            </label>
          )}
          {naming && (
            <label className="grid gap-1.5 min-w-0">
              {label}
              <input autoFocus className="tn-input w-full" value={name} maxLength={kind === 'rename' ? 200 : 64}
                onChange={e => setName(e.target.value)} onFocus={e => e.target.select()} />
            </label>
          )}
          {(duplicate || busy || error) && (
            <p role="alert" style={{ color: 'var(--fail)' }}>
              {duplicate ? 'That project name is already in use.' : busy ? 'Stop generating before deleting this chat.' : error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className="tn-btn" onClick={onClose}>Cancel</button>
            <button type="submit" disabled={disabled} className={removing ? 'tn-btn tn-btn-danger' : 'tn-btn tn-btn-primary'}>
              {removing ? 'Delete' : kind === 'newProject' ? 'Create project' : kind === 'move' ? 'Move chat' : 'Save'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
