// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useRef, useEffect, useState, useCallback, type CSSProperties } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { SuggestionNotice } from './SuggestionNotice';
import { MessageBubble } from './MessageBubble';
import { InputArea } from './InputArea';
import { StreamingDots } from './StreamingDots';
import { useAppStore } from '../../lib/store';
import { shouldAutoplayFinishedReply, useTtsStore } from '../../lib/tts';
import { stripThinkTags } from '../../lib/message-text';
import { reviewText, validReview } from '../../lib/plan-review';
import { ArrowDown, ArrowDownLeft, CalendarDays, CalendarRange, NotebookPen, Trophy, Cable, X, type LucideIcon } from 'lucide-react';
import friday from '../../../landing/art/friday.webp';
import { listConnectors } from '../../lib/connectors-api';

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return 'Good morning';
  if (hour >= 12 && hour < 17) return 'Good afternoon';
  if (hour >= 17 && hour < 23) return 'Good evening';
  return 'Good evening';
}

export function ChatArea() {
  const activeId = useAppStore((s) => s.activeId);
  const messages = useAppStore((s) => s.messages);
  const streamState = useAppStore((s) => s.streamState);
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(() => {
    if (location.state?.codeReview === true) {
      window.dispatchEvent(new Event('friday:code-review'));
    } else if (location.state?.discussToday === true) {
      window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'What should I focus on today?' }));
    } else return;
    navigate('/chat', { replace: true, state: null });
  }, [location.state, navigate]);
  const listRef = useRef<HTMLDivElement>(null);
  const shouldAutoScroll = useRef(true);
  const wasStreaming = useRef(false);
  const lastScrollTop = useRef(0);
  const isCurrentChatStreaming = streamState.isStreaming && streamState.conversationId === activeId;

  // Autoplay: speak a reply once it is finished, never while it streams -- a
  // partial sentence would be synthesized and then cut off by the next chunk.
  // autoSpokenId fences the message so re-renders cannot repeat it.
  const voiceOutputEnabled = useAppStore((s) => s.settings.voiceOutputEnabled);
  const voiceAutoplay = useAppStore((s) => s.settings.voiceAutoplay);
  // Probe the backend as soon as voice output is switched on. Without this the
  // first reply could never autoplay: `available` is only set by ensureHealth,
  // which until now ran solely from the per-message read-aloud button -- and
  // that button does not exist until a reply is already on screen.
  useEffect(() => {
    if (!voiceOutputEnabled) return;
    useTtsStore.getState().ensureHealth();
  }, [voiceOutputEnabled]);

  // Speak on the falling edge of a stream -- the moment a reply finishes -- and
  // never merely because a finished reply happens to be on screen. Opening the
  // app or switching conversations would otherwise read stale history aloud,
  // and browsers block that anyway: playback with no preceding user gesture is
  // rejected outright, so the failure would be silent in both senses.
  const streamingConversationRef = useRef<string | null>(null);
  useEffect(() => {
    const last = messages[messages.length - 1];
    const tts = useTtsStore.getState();
    const justFinished = shouldAutoplayFinishedReply(
      streamingConversationRef.current,
      activeId,
      streamState.isStreaming,
      last,
      tts.autoSpokenId,
    );
    streamingConversationRef.current = isCurrentChatStreaming ? activeId : null;

    if (!justFinished) return;
    if (!voiceOutputEnabled || !voiceAutoplay) return;

    if (!last || last.role !== 'assistant' || activeId === null) return;

    // Model loading may still be in flight when a fast reply completes. Wait
    // for the probe, then confirm that this is still the active finished reply.
    const completedConversationId = activeId;
    const completedMessageId = last.id;
    void tts.ensureHealth().then(() => {
      const app = useAppStore.getState();
      const currentTts = useTtsStore.getState();
      const currentLast = app.messages[app.messages.length - 1];
      if (app.activeId !== completedConversationId || app.streamState.isStreaming) return;
      if (!app.settings.voiceOutputEnabled || !app.settings.voiceAutoplay) return;
      if (currentLast?.id !== completedMessageId || currentTts.available !== true) return;
      if (currentTts.autoSpokenId === completedMessageId) return;

      const previous = app.messages[app.messages.length - 3]?.review;
      const text = validReview(currentLast.review)
        ? reviewText(currentLast.review, validReview(previous) ? previous : undefined)
        : stripThinkTags(currentLast.content);
      if (!text) return;
      currentTts.markAutoSpoken(completedMessageId);
      void currentTts.speak(completedMessageId, text);
    });
  }, [activeId, messages, streamState.isStreaming, isCurrentChatStreaming, voiceOutputEnabled, voiceAutoplay]);
  const currentStreamContent = isCurrentChatStreaming ? streamState.content : '';

  // Check if any data sources are connected
  const [hasConnectedSources, setHasConnectedSources] = useState<boolean | null>(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);

  useEffect(() => {
    listConnectors()
      .then((list) => setHasConnectedSources(list.some((c) => c.connected)))
      .catch(() => setHasConnectedSources(null));
  }, []);

  useEffect(() => {
    // Sending a message always pins the view to the bottom, even if the
    // user had scrolled up to read earlier messages.
    if (isCurrentChatStreaming && !wasStreaming.current) {
      shouldAutoScroll.current = true;
    }
    wasStreaming.current = isCurrentChatStreaming;
    if (shouldAutoScroll.current && listRef.current) {
      const list = listRef.current;
      const last = messages[messages.length - 1];
      // With a tall review, keep the recommendation visible above the fold.
      const plan = !isCurrentChatStreaming && last?.review
        && list.querySelector('.plan-summary[data-latest="true"]');
      list.scrollTop = plan
        ? list.scrollTop + plan.getBoundingClientRect().top - list.getBoundingClientRect().top - 20
        : list.scrollHeight;
    }
  }, [messages, currentStreamContent, isCurrentChatStreaming]);

  const handleScroll = () => {
    if (!listRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = listRef.current;
    const distance = scrollHeight - scrollTop - clientHeight;
    const scrolledUp = scrollTop < lastScrollTop.current;
    lastScrollTop.current = scrollTop;
    if (scrolledUp && distance >= 1) {
      // Any upward scroll away from the bottom stops autoscroll immediately,
      // so streaming content never fights the user (no jitter). Sub-1px
      // upward movement (elastic bounce settling at the bottom) is ignored.
      shouldAutoScroll.current = false;
    } else if (!scrolledUp) {
      // Re-engage when scrolled back to the bottom. < 2 rather than < 1:
      // at fractional zoom levels the at-bottom residual can reach 1px,
      // which would otherwise leave autoscroll permanently disengaged.
      shouldAutoScroll.current = distance < 2;
    }
  };

  const isEmpty = messages.length === 0 && !isCurrentChatStreaming;

  // Starters fill the composer; nothing is sent until the person presses Send.
  const starters: Array<{ title: string; prompt: string; icon: LucideIcon }> = [
    { icon: CalendarDays, title: 'Brief me on today', prompt: 'Show my morning brief.' },
    { icon: CalendarRange, title: 'Review my week', prompt: 'Prepare my weekly review.' },
    { icon: NotebookPen, title: 'Draft a project update', prompt: 'Draft a short status update for my project: ' },
    { icon: Trophy, title: 'Log a win', prompt: 'Add this to my achievements so it lands on my resume: ' },
  ];

  const places: Array<{ label: string; onClick: () => void }> = [
    { label: 'Today', onClick: () => navigate('/today') },
    { label: 'Data Sources', onClick: () => navigate('/data-sources') },
    { label: 'Skills', onClick: () => navigate('/skills') },
    {
      label: 'Messaging channels',
      onClick: () => { navigate('/data-sources'); setTimeout(() => window.dispatchEvent(new CustomEvent('switch-tab', { detail: 'messaging' })), 100); },
    },
    { label: 'Walkthrough', onClick: () => navigate('/get-started') },
  ];

  const compose = (text: string) => {
    window.dispatchEvent(new CustomEvent('friday:compose', { detail: text }));
  };
  return (
    <div className="flex flex-col h-full">
      {/* Data sources banner */}
      {hasConnectedSources === false && !bannerDismissed && (
        <div className="px-4 sm:px-6 pt-4 shrink-0">
          <div
            className="tn-connect mx-auto flex items-center gap-3 px-4 py-2 text-[14px]"
            style={{ maxWidth: 'calc(var(--chat-max-width) - 48px)', '--station-fill': 'var(--color-surface)' } as CSSProperties}
          >
            <Cable size={17} aria-hidden="true" className="hidden sm:block shrink-0" />
            <span className="flex-1" style={{ color: 'var(--color-text-secondary)' }}>
              Ask about your email and notes.<span className="hidden lg:inline"> Connect Gmail or Notion to get started.</span>
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => navigate('/data-sources')}
                className="tn-btn tn-btn-sm"
              >
                Connect
              </button>
              <button
                type="button"
                onClick={() => setBannerDismissed(true)}
                className="tn-icon-btn"
                aria-label="Dismiss"
                title="Dismiss"
              >
                <X size={16} />
              </button>
            </div>
          </div>
        </div>
      )}
      <div
        ref={listRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto"
      >
        {isEmpty ? (
          <div className="tn-welcome mx-auto w-full max-w-[var(--chat-max-width)] px-4 sm:px-6">
            <div className="tn-journey">
              <div className="tn-journey-copy">
                <div className="tn-eyebrow"><i className="friday-route" aria-hidden="true" /> Friday</div>
                <h2 className="tn-greeting">{getGreeting()}<span>.</span></h2>
                <p>What would you like to work on?</p>
              </div>
              <img src={friday} width="175" height="175" alt="" />
            </div>
            <div>
              <SuggestionNotice review={() => navigate('/today')} />
            </div>

            <ul className="tn-starters mt-5" aria-label="Starters">
              {starters.map((s) => (
                <li key={s.title}>
                  <button type="button" onClick={() => compose(s.prompt)} className="tn-starter group">
                    <s.icon size={20} aria-hidden="true" className="tn-starter-symbol" />
                    <span className="font-semibold text-[15px]" style={{ color: 'var(--color-text)' }}>{s.title}</span>
                    <span className="text-[13px] leading-[18px]" style={{ color: 'var(--color-text-tertiary)' }}>
                      {s.prompt}
                    </span>
                    <ArrowDownLeft size={16} aria-hidden="true" className="tn-starter-icon" />
                  </button>
                </li>
              ))}
            </ul>

            <nav aria-label="Go to" className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 mt-5 px-0.5 text-[13px]">
              <span style={{ color: 'var(--color-text-tertiary)' }}>Go to</span>
              {places.map((p) => (
                <button key={p.label} type="button" onClick={p.onClick} className="tn-link-quiet">
                  {p.label}
                </button>
              ))}
            </nav>
          </div>
        ) : (
          <div className="max-w-[var(--chat-max-width)] mx-auto px-4 sm:px-6 py-8">
            {messages.map((msg, i) => {
              const isLastAssistant =
                i === messages.length - 1 && msg.role === 'assistant';
              return (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  previousReview={messages[i - 2]?.review}
                  latest={isLastAssistant}
                  isLive={isLastAssistant && isCurrentChatStreaming}
                />
              );
            })}
            {(() => {
              if (!isCurrentChatStreaming || streamState.content !== '') return null;
              // For research messages the ResearchTimeline handles its own
              // pre-content loading state: suppress the live route head.
              const last = messages[messages.length - 1];
              if (last?.role === 'assistant' && last.isResearch) return null;
              return (
                <div className="flex justify-start mb-4">
                  <StreamingDots phase={streamState.phase} />
                </div>
              );
            })()}
          </div>
        )}
      </div>
      <InputArea />
    </div>
  );
}
