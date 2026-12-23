// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useState } from 'react';
import { Menu } from '@base-ui/react/menu';
import { ChevronDown, Ellipsis, FolderInput, LoaderCircle, Pencil, Pin, PinOff, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../../lib/store';
import { SidebarPopup, type HistoryAction } from './HistoryActions';
import type { Conversation } from '../../types';

interface Props {
  projectId?: string;
  searchQuery: string;
  onAction: (action: HistoryAction) => void;
  onSelect: (id: string) => void;
  onPin: () => void;
}

export function ConversationList({ projectId, searchQuery, onAction, onSelect, onPin }: Props) {
  const conversations = useAppStore(s => s.conversations);
  const activeId = useAppStore(s => s.activeId);
  const streamingId = useAppStore(s => s.streamState.isStreaming ? s.streamState.conversationId : null);
  const togglePin = useAppStore(s => s.togglePin);
  const [menu] = useState(() => Menu.createHandle<string>());
  const [pinsOpen, setPinsOpen] = useState(true);

  const query = searchQuery.toLowerCase();
  const visible = conversations.filter(chat =>
    (!projectId || chat.projectId === projectId) &&
    (!query || chat.title.toLowerCase().includes(query) ||
      chat.messages.some(message => message.content?.toLowerCase().includes(query))),
  );
  const pins = visible.filter(c => c.pinnedAt != null).sort((a, b) => b.pinnedAt! - a.pinnedAt!);
  const recent = visible.filter(c => c.pinnedAt == null);

  function row(chat: Conversation) {
    const active = chat.id === activeId;
    return (
      <div key={chat.id} className="tn-convo" data-active={active || undefined}>
        <button
          className="tn-convo-title"
          onClick={() => onSelect(chat.id)}
          onDoubleClick={() => onAction({ kind: 'rename', chat })}
          title={chat.title + ' · ' + new Date(chat.updatedAt).toLocaleString()}
          aria-current={active || undefined}
        >
          {chat.id === streamingId && <LoaderCircle size={14} className="motion-safe:animate-spin shrink-0" aria-label="Generating" />}
          <span className="truncate">{chat.title}</span>
        </button>
        <Menu.Trigger handle={menu} payload={chat.id} className="tn-strip-icon tn-convo-more"
          aria-label={'Options for ' + chat.title}><Ellipsis size={17} /></Menu.Trigger>
      </div>
    );
  }

  return (
    <div className="tn-history">
      {pins.length > 0 && (
        <section aria-label="Pinned chats">
          <h2>
            <button className="tn-history-label" aria-expanded={pinsOpen || !!query} disabled={!!query}
              onClick={() => setPinsOpen(open => !open)}>
              <Pin size={13} /> Pinned
              {!query && <ChevronDown size={14} className={pinsOpen ? '' : '-rotate-90'} />}
            </button>
          </h2>
          {(pinsOpen || query) && pins.map(row)}
        </section>
      )}
      {(recent.length > 0 || !pins.length) && (
        <section aria-label={query ? 'Search results' : 'Recent chats'}>
          <h2 className="tn-history-label">{query ? 'Search results' : 'Recent chats'}</h2>
          {recent.map(row)}
          {!recent.length && (
            <p className="tn-history-empty">{query ? 'No matching chats.' : projectId
              ? 'Start a chat here or move one from your history.' : 'Your conversations will appear here.'}</p>
          )}
        </section>
      )}
      <Menu.Root handle={menu}>
        {({ payload }) => {
          const chat = conversations.find(c => c.id === payload);
          if (!chat) return null;
          const pinned = chat.pinnedAt != null;
          return (
            <SidebarPopup>
              <Menu.Item onClick={() => {
                try {
                  togglePin(chat.id);
                  if (!pinned) { setPinsOpen(true); onPin(); }
                } catch {
                  toast.error('Could not save pin. Check your browser storage.');
                }
              }}>
                {pinned ? <PinOff /> : <Pin />} {pinned ? 'Unpin chat' : 'Pin chat'}
              </Menu.Item>
              <Menu.Item onClick={() => onAction({ kind: 'rename', chat })}><Pencil /> Rename</Menu.Item>
              <Menu.Item onClick={() => onAction({ kind: 'move', chat })}><FolderInput /> Move to project</Menu.Item>
              <Menu.Separator />
              <Menu.Item disabled={chat.id === streamingId} className="tn-menu-danger" onClick={() => onAction({ kind: 'delete', chat })}>
                <Trash2 /> Delete
              </Menu.Item>
            </SidebarPopup>
          );
        }}
      </Menu.Root>
    </div>
  );
}
