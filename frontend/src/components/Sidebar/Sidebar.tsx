// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useState } from 'react';
import { useNavigate, useLocation } from 'react-router';
import { Plus, Search, PanelLeftClose, PanelLeft, CircleHelp } from 'lucide-react';
import { ConversationList } from './ConversationList';
import { useAppStore } from '../../lib/store';

const NAV_GROUPS: Array<{ label: string; items: Array<{ path: string; label: string }> }> = [
  {
    label: 'Work',
    items: [
      { path: '/', label: 'Chat' },
      { path: '/today', label: 'Today' },
      { path: '/agents', label: 'Agents' },
      { path: '/data-sources', label: 'Data Sources' },
      { path: '/skills', label: 'Skills' },
    ],
  },
  {
    label: 'System',
    items: [
      { path: '/dashboard', label: 'Overview' },
      { path: '/logs', label: 'Logs' },
      { path: '/settings', label: 'Settings' },
    ],
  },
];

export function Sidebar() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchQuery, setSearchQuery] = useState('');

  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const toggleSidebar = useAppStore((s) => s.toggleSidebar);
  const createConversation = useAppStore((s) => s.createConversation);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const messages = useAppStore((s) => s.messages);

  const handleNewChat = () => {
    if (messages.length > 0) createConversation(selectedModel);
    navigate('/');
  };

  const walkthroughActive = location.pathname === '/get-started';

  return (
    <>
      {!sidebarOpen && (
        <button
          onClick={toggleSidebar}
          className="tn-strip fixed top-4 left-3 z-30 w-8 h-8 flex items-center justify-center rounded-[2px] cursor-pointer"
          aria-label="Open sidebar"
        >
          <PanelLeft size={16} />
        </button>
      )}

      <aside
        className={`
          tn-strip flex flex-col h-full shrink-0 transition-[width] duration-200 ease-out overflow-hidden
          fixed md:relative z-30
          ${sidebarOpen ? 'w-[232px]' : 'w-0'}
        `}
        style={{ ['--station-fill' as string]: 'var(--strip-bg)' }}
      >
        <div className="flex flex-col h-full w-[232px] overflow-y-auto">
          <div className="flex items-center justify-between pl-5 pr-3 h-16 shrink-0">
            <button
              onClick={() => navigate('/')}
              className="tn-wordmark cursor-pointer rounded-[2px]"
              aria-label="Friday, go to chat"
            >
              Friday
            </button>
            <button onClick={toggleSidebar} className="tn-strip-icon" aria-label="Close sidebar">
              <PanelLeftClose size={16} />
            </button>
          </div>

          <div className="px-5 pt-4 pb-2 shrink-0 flex flex-col gap-2.5">
            <div className="flex items-center justify-between">
              <h2 className="tn-strip-label">Conversations</h2>
              <button
                onClick={handleNewChat}
                className="tn-strip-icon w-auto shrink-0 whitespace-nowrap px-2 gap-1.5 text-[13px] font-medium"
                style={{ color: 'var(--strip-text)' }}
                title="New chat"
              >
                <Plus size={14} aria-hidden="true" />
                New chat
              </button>
            </div>
            <div className="relative">
              <Search
                size={14}
                aria-hidden="true"
                className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                style={{ color: 'var(--strip-muted)' }}
              />
              <input
                type="search"
                placeholder="Filter chats"
                aria-label="Filter chats"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="tn-strip-input"
              />
            </div>
          </div>

          <div className="flex-1 overflow-y-auto pb-2 min-h-[96px]">
            <ConversationList searchQuery={searchQuery} />
          </div>

          <div aria-hidden="true" className="mx-5 shrink-0" style={{ height: 1, background: 'var(--strip-rule)' }} />

          <nav aria-label="Primary" className="pt-4 pb-3 flex flex-col gap-3 shrink-0">
            {NAV_GROUPS.map((group) => (
              <div key={group.label} className="flex flex-col">
                <h2 className="tn-strip-label tn-strip-label-ruled pl-5 pr-5 pb-1">{group.label}</h2>
                {group.items.map((item) => (
                  <button
                    key={item.path}
                    onClick={() => navigate(item.path)}
                    className="tn-strip-row"
                    aria-current={location.pathname === item.path ? 'page' : undefined}
                  >
                    <span className="truncate">{item.label}</span>
                  </button>
                ))}
              </div>
            ))}
          </nav>

          <div className="shrink-0 px-3 py-2 flex items-center" style={{ borderTop: '1px solid var(--strip-rule)' }}>
            <button
              onClick={() => navigate('/get-started')}
              className="tn-strip-icon w-auto px-2 gap-2 text-[13px]"
              aria-current={walkthroughActive ? 'page' : undefined}
              style={walkthroughActive ? { color: 'var(--strip-text)' } : undefined}
            >
              <CircleHelp size={15} aria-hidden="true" />
              <span>Walkthrough</span>
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
