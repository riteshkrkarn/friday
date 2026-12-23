// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useEffect } from 'react';
import { Outlet, useNavigate, useLocation } from 'react-router';
import { ChevronDown, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { useAppStore } from '../lib/store';
import { checkHealth } from '../lib/api';
import { modelDisplayName } from '../lib/model-catalogue';

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const serverInfo = useAppStore((s) => s.serverInfo);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const modelLoading = useAppStore((s) => s.modelLoading);
  const deepResearch = useAppStore((s) => s.deepResearch);
  const conversations = useAppStore((s) => s.conversations);
  const activeId = useAppStore((s) => s.activeId);
  const systemPanelOpen = useAppStore((s) => s.systemPanelOpen);
  const toggleSystemPanel = useAppStore((s) => s.toggleSystemPanel);
  const setCommandPaletteOpen = useAppStore((s) => s.setCommandPaletteOpen);
  const apiReachable = useAppStore((s) => s.apiReachable);
  const setApiReachable = useAppStore((s) => s.setApiReachable);

  useEffect(() => {
    const check = () => checkHealth().then(setApiReachable);
    check();
    const interval = setInterval(check, 30000);
    const onFocus = () => check();
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
    };
  }, [setApiReachable]);

  const navigate = useNavigate();
  const location = useLocation();
  const isChat = location.pathname === '/chat';
  const conversationTitle = isChat
    ? conversations.find((c) => c.id === activeId)?.title
    : undefined;

  const modelId = selectedModel || serverInfo?.model || '';
  const modelLabel = deepResearch ? 'Deep Research' : modelLoading ? 'Loading…' : modelDisplayName(modelId);
  const offline = apiReachable === false;
  const shortcut = navigator.platform?.includes('Mac') ? '⌘' : 'Ctrl';

  return (
    <div className="flex flex-col h-full w-full overflow-hidden relative" style={{ background: 'var(--color-bg)' }}>
      <SystemPulse apiReachable={apiReachable} />

      <div className="flex flex-1 min-h-0 relative z-10">
        <Sidebar />
        {sidebarOpen && (
          <div
            className="tn-scrim z-20 md:hidden"
            onClick={() => useAppStore.getState().setSidebarOpen(false)}
          />
        )}
        <main className="tn-main flex-1 flex flex-col min-w-0 h-full relative overflow-hidden" style={{ background: 'var(--color-bg)' }}>
          <header className={`tn-topbar ${sidebarOpen ? 'pl-5' : 'pl-14'}`}>
            <button
              type="button"
              className="tn-model-picker"
              onClick={() => setCommandPaletteOpen(true)}
              aria-label={`Switch model, ${modelLabel}`}
              aria-haspopup="dialog"
              title={`${modelId ? modelId + ' · ' : ''}Switch model (${shortcut}+K)`}
            >
              {!offline && (
                <span
                  className="size-2 rounded-full shrink-0"
                  style={{ background: apiReachable ? 'var(--line-local)' : 'var(--color-text-tertiary)' }}
                  aria-hidden="true"
                />
              )}
              <span className="truncate">{modelLabel}</span>
              <ChevronDown size={15} className="shrink-0" aria-hidden="true" />
            </button>
            {conversationTitle && (
              <h1 className="tn-topbar-title truncate" title={conversationTitle}>{conversationTitle}</h1>
            )}
            <div className="flex items-center gap-1 ml-auto shrink-0">
              {offline && (
                <button
                  type="button"
                  className="tn-link text-[13px] font-medium px-2"
                  style={{ color: 'var(--fail)' }}
                  onClick={() => navigate('/settings#connection')}
                  title="Friday is offline. Open connection settings"
                >
                  Offline
                </button>
              )}
              {isChat && (
                <button
                  onClick={toggleSystemPanel}
                  className="tn-icon-btn"
                  aria-label={`${systemPanelOpen ? 'Hide' : 'Show'} system panel`}
                  aria-pressed={systemPanelOpen}
                  title={`${systemPanelOpen ? 'Hide' : 'Show'} system panel (${shortcut}+I)`}
                >
                  {systemPanelOpen ? <PanelRightClose size={17} /> : <PanelRightOpen size={17} />}
                </button>
              )}
              <ApprovalBell inline />
            </div>
          </header>

          <div className="flex-1 flex flex-col min-w-0 min-h-0 relative">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
