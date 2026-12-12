// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useEffect } from 'react';
import { Outlet, useNavigate, useLocation } from 'react-router';
import { Mic, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { Kbd, LiveRoute, type LiveStop } from './transit';
import { useAppStore } from '../lib/store';
import { checkHealth } from '../lib/api';
import { formatMs, lineForEngine, lineForModel } from '../lib/transit-lines';

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const serverInfo = useAppStore((s) => s.serverInfo);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const models = useAppStore((s) => s.models);
  const modelLoading = useAppStore((s) => s.modelLoading);
  const deepResearch = useAppStore((s) => s.deepResearch);
  const isStreaming = useAppStore((s) => s.streamState.isStreaming);
  const messages = useAppStore((s) => s.messages);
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
  const isChat = location.pathname === '/';
  const conversationTitle = isChat
    ? conversations.find((c) => c.id === activeId)?.title
    : undefined;

  // The route a request takes right now. Every stop comes from real state:
  // the /health check, the server's engine, the selected model, the last reply.
  const modelId = selectedModel || serverInfo?.model || '';
  const owner = models.find((m) => m.id === modelId)?.owned_by;
  const lastReply = [...messages]
    .reverse()
    .find((m) => m.role === 'assistant' && m.telemetry?.model_id === modelId);
  const engine = lastReply?.telemetry?.engine || (serverInfo?.engine !== 'multi' ? serverInfo?.engine : undefined);
  const latency = lastReply?.telemetry?.total_ms;
  const offline = apiReachable === false;
  const checking = apiReachable == null;

  const stops: LiveStop[] = [
    { id: 'device', line: 'local', label: 'This device', state: 'open', compact: true },
    {
      id: 'server',
      line: 'local',
      label: 'Friday',
      state: offline ? 'failed' : checking ? 'unavailable' : 'open',
      detail: offline ? 'offline' : checking ? 'checking' : undefined,
      title: offline ? 'Friday server is not answering' : 'Friday server',
    },
  ];
  if (engine && !offline) {
    stops.push({ id: 'engine', line: lineForEngine(engine), label: engine, state: 'open', mono: true, compact: true });
  }
  stops.push({
    id: 'model',
    line: deepResearch ? 'data' : lineForModel(modelId, owner),
    label: deepResearch ? 'Deep Research' : modelId || 'Choose a model',
    mono: !!modelId && !deepResearch,
    state: offline ? 'unavailable' : !modelId || modelLoading ? 'unavailable' : isStreaming ? 'current' : 'open',
    detail: modelLoading ? 'loading' : isStreaming ? 'answering' : latency != null ? formatMs(latency) : undefined,
    onClick: () => setCommandPaletteOpen(true),
    title: 'Switch model (⌘K)',
  });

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
        <main className="flex-1 flex flex-col min-w-0 h-full relative overflow-hidden" style={{ background: 'var(--color-bg)' }}>
          <header
            className={`tn-topbar ${!sidebarOpen ? 'pl-14' : 'pl-5 md:pl-8'}`}
            data-offline={offline || undefined}
          >
            {conversationTitle && (
              <>
                <h1 className="tn-topbar-title" title={conversationTitle}>{conversationTitle}</h1>
                <span aria-hidden="true" className="tn-topbar-divider hidden md:block" />
              </>
            )}

            <LiveRoute stops={stops} className={conversationTitle ? 'hidden md:flex' : ''} />

            {offline && (
              <button
                onClick={() => navigate('/settings#connection')}
                className="tn-link text-[13px] font-medium shrink-0 whitespace-nowrap"
              >
                Configure endpoint
              </button>
            )}

            <div className="flex items-center gap-1.5 ml-auto shrink-0">
              <button
                onClick={() => navigate('/today')}
                className="tn-btn tn-btn-ghost tn-btn-sm hidden xl:inline-flex"
                style={{ color: 'var(--color-text-secondary)' }}
                title="Open Today and Quick Capture"
              >
                <Mic size={14} />
                <span>Quick Capture</span>
                <Kbd>RCtrl ×2</Kbd>
              </button>

              <ApprovalBell inline />

              {isChat && (
                <button
                  onClick={toggleSystemPanel}
                  className="tn-icon-btn"
                  aria-label={`${systemPanelOpen ? 'Hide' : 'Show'} system panel`}
                  aria-pressed={systemPanelOpen}
                  title={`${systemPanelOpen ? 'Hide' : 'Show'} system panel (${navigator.platform.includes('Mac') ? '⌘' : 'Ctrl'}+I)`}
                >
                  {systemPanelOpen ? <PanelRightClose size={17} /> : <PanelRightOpen size={17} />}
                </button>
              )}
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
