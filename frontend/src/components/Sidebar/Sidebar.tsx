// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useRef, useState } from 'react';
import { Menu } from '@base-ui/react/menu';
import { useNavigate, useLocation } from 'react-router';
import {
  ArrowLeft, Blocks, Bot, CalendarDays, Cable, ChartNoAxesColumn, ChevronRight, Compass,
  CircleHelp, Ellipsis, FileCode2, Folder, FolderPlus, Gauge, Globe, LayoutGrid, MessageCircle, Mic,
  PanelLeftClose, PanelLeft, Pencil, Plus, Search, Settings2, ScrollText, Trash2, X,
} from 'lucide-react';
import fridayMark from '../../../landing/friday.svg';
import { ConversationList } from './ConversationList';
import { HistoryDialog, SidebarPopup, type HistoryAction } from './HistoryActions';
import { useAppStore } from '../../lib/store';
import { MatchBadge } from '../../pages/HackathonSchedule';

const tools = [
  { path: '/agents', label: 'Agents', icon: Bot },
  { path: '/data-sources', label: 'Data Sources', icon: Cable },
  { path: '/skills', label: 'Skills', icon: Blocks },
  { path: '/dashboard', label: 'Overview', icon: ChartNoAxesColumn },
  { path: '/quotas', label: 'Model quotas', icon: Gauge },
  { path: '/logs', label: 'Logs', icon: ScrollText },
];

export function Sidebar() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [query, setQuery] = useState('');
  const [projectId, setProjectId] = useState<string>();
  const [action, setAction] = useState<HistoryAction | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const sidebarOpen = useAppStore(s => s.sidebarOpen);
  const toggleSidebar = useAppStore(s => s.toggleSidebar);
  const streaming = useAppStore(s => s.streamState.isStreaming);
  const projects = useAppStore(s => s.projects);
  const project = projects.find(p => p.id === projectId);
  const searching = Boolean(query.trim());

  function browse(id?: string) {
    setProjectId(id);
    setQuery('');
    if (scroll.current) scroll.current.scrollTop = 0;
  }

  function go(path: string, codeReview = false) {
    setQuery('');
    navigate(path, { state: codeReview ? { codeReview: true } : null });
    if (window.matchMedia('(max-width: 767px)').matches) {
      useAppStore.getState().setSidebarOpen(false);
    }
  }

  function newChat() {
    const store = useAppStore.getState();
    const active = store.conversations.find(c => c.id === store.activeId);
    if (store.messages.length || active?.projectId !== project?.id) {
      store.createConversation(store.selectedModel, project?.id);
    }
    browse(project?.id);
    go('/chat');
  }

  return (
    <>
      {!sidebarOpen && (
        <button onClick={toggleSidebar}
          className="tn-strip fixed top-3 left-3 z-30 w-8 h-8 flex items-center justify-center rounded-lg cursor-pointer"
          aria-label="Open sidebar">
          <PanelLeft size={16} />
        </button>
      )}
      <aside
        aria-label="Friday sidebar"
        inert={!sidebarOpen}
        data-open={sidebarOpen}
        className="tn-strip tn-sidebar fixed md:relative z-30 h-full shrink-0 overflow-hidden"
      >
        <div className="tn-sidebar-inner flex flex-col h-full">
          <div className="tn-sidebar-brand flex items-center justify-between pl-5 pr-3 shrink-0">
            <button onClick={() => go('/chat')} className="tn-wordmark" aria-label="Friday, go to chat">
              <img src={fridayMark} alt="" width="34" height="34" /> Friday
            </button>
            <button onClick={toggleSidebar} className="tn-strip-icon" aria-label="Close sidebar">
              <PanelLeftClose size={17} />
            </button>
          </div>
          <div className="px-3.5 pb-2 shrink-0">
            <button onClick={newChat} className="tn-new-chat" title={project ? 'New chat in ' + project.name : 'New chat'}>
              <Plus size={17} aria-hidden="true" /> {project ? 'New chat in project' : 'New chat'}
            </button>
            <div className="relative mt-2">
              <Search size={15} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" style={{ color: 'var(--strip-muted)' }} />
              <input
                type="search" placeholder={project ? 'Search this project' : 'Search chats'}
                aria-label="Search chats" value={query}
                onChange={e => {
                  setQuery(e.target.value);
                  if (scroll.current) scroll.current.scrollTop = 0;
                }}
                onKeyDown={e => { if (e.key === 'Escape') setQuery(''); }}
                className="tn-strip-input"
              />
              {query && <button className="tn-strip-icon absolute right-1 top-1" aria-label="Clear search" onClick={() => setQuery('')}><X size={14} /></button>}
            </div>
          </div>

          <div ref={scroll} className="tn-sidebar-scroll flex-1 min-h-0 overflow-y-auto pb-2">
            {!searching && (
              <nav aria-label="Primary" className="flex flex-col">
                <button onClick={() => go('/chat')} className="tn-strip-row" aria-current={pathname === '/chat' ? 'page' : undefined}>
                  <MessageCircle size={17} /> Chat
                </button>
                <button onClick={() => go('/today')} className="tn-strip-row" aria-current={pathname === '/today' ? 'page' : undefined}>
                  <CalendarDays size={17} /> Today
                </button>
                <button onClick={() => go('/hackathons')} className="tn-strip-row" aria-current={pathname === '/hackathons' ? 'page' : undefined}>
                  <Compass size={17} /> Hackathons <MatchBadge />
                </button>
                <Menu.Root>
                  <Menu.Trigger className="tn-strip-row" data-selected={tools.some(t => pathname === t.path) || undefined}>
                    <LayoutGrid size={17} /> Tools <ChevronRight size={15} className="ml-auto" />
                  </Menu.Trigger>
                  <SidebarPopup>
                    <Menu.Item disabled={streaming} onClick={() => {
                      useAppStore.getState().setDeepResearch(true);
                      go('/chat');
                    }}><Globe /> Deep Research</Menu.Item>
                    <Menu.Item onClick={() => go('/today#capture')}><Mic /> Quick Capture</Menu.Item>
                    <Menu.Item disabled={streaming} onClick={() => go('/chat', true)}><FileCode2 /> Code review</Menu.Item>
                    <Menu.Separator />
                    {tools.map(({ path, icon: Icon, label }) => (
                      <Menu.Item key={path} onClick={() => go(path)} aria-current={pathname === path ? 'page' : undefined}>
                        <Icon /> {label}
                      </Menu.Item>
                    ))}
                  </SidebarPopup>
                </Menu.Root>
                <Menu.Root>
                  <Menu.Trigger className="tn-strip-row" data-selected={project ? true : undefined}>
                    <Folder size={17} /> Projects <ChevronRight size={15} className="ml-auto" />
                  </Menu.Trigger>
                  <SidebarPopup>
                    <Menu.Item onClick={() => setAction({ kind: 'newProject' })}><FolderPlus /> New project</Menu.Item>
                    {projects.length > 0 && <Menu.Separator />}
                    {projects.map(p => (
                      <Menu.Item key={p.id} onClick={() => browse(p.id)} aria-current={p.id === project?.id || undefined}>
                        <Folder /> <span className="truncate">{p.name}</span>
                      </Menu.Item>
                    ))}
                  </SidebarPopup>
                </Menu.Root>
              </nav>
            )}
            {project && (
              <div className="tn-project-heading flex items-center mx-3 gap-1">
                <button className="flex items-center gap-2 min-w-0 flex-1 cursor-pointer" onClick={() => browse()} aria-label="Back to all chats" title="Back to all chats">
                  <ArrowLeft size={16} className="shrink-0" /><span className="truncate">{project.name}</span>
                </button>
                <Menu.Root>
                  <Menu.Trigger className="tn-strip-icon shrink-0" aria-label="Project options"><Ellipsis size={17} /></Menu.Trigger>
                  <SidebarPopup>
                    <Menu.Item onClick={() => setAction({ kind: 'renameProject', project })}><Pencil /> Rename project</Menu.Item>
                    <Menu.Item className="tn-menu-danger" onClick={() => setAction({ kind: 'removeProject', project })}><Trash2 /> Delete project</Menu.Item>
                  </SidebarPopup>
                </Menu.Root>
              </div>
            )}
            <ConversationList
              projectId={project?.id} searchQuery={query.trim()} onAction={setAction}
              onSelect={id => { useAppStore.getState().selectConversation(id); go('/chat'); }}
              onPin={() => { if (scroll.current) scroll.current.scrollTop = 0; }}
            />
          </div>
          <div className="tn-sidebar-footer flex items-center shrink-0">
            <button className="tn-strip-row flex-1" aria-current={pathname === '/settings' ? 'page' : undefined} onClick={() => go('/settings')}>
              <Settings2 size={17} /> Settings
            </button>
            <button className="tn-strip-icon" aria-label="Walkthrough" title="Walkthrough" aria-current={pathname === '/get-started' ? 'page' : undefined} onClick={() => go('/get-started')}>
              <CircleHelp size={17} />
            </button>
          </div>
        </div>
      </aside>
      {action && <HistoryDialog action={action} onClose={() => setAction(null)} onBrowse={browse} />}
    </>
  );
}
