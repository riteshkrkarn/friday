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
import { ArrowDown, X } from 'lucide-react';
import { Station } from '../transit';
import { listConnectors } from '../../lib/connectors-api';

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return 'Good morning';
  if (hour >= 12 && hour < 17) return 'Good afternoon';
  if (hour >= 17 && hour < 23) return 'Good evening';
  return 'Working late?';
}

export function ChatArea() {
  const activeId = useAppStore((s) => s.activeId);
  const messages = useAppStore((s) => s.messages);
  const streamState = useAppStore((s) => s.streamState);
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(() => {
    if (location.state?.discussToday !== true) return;
    window.dispatchEvent(new CustomEvent('friday:compose', { detail: 'What should I focus on today?' }));
    navigate('/', { replace: true, state: null });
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
  const starters: Array<{ title: string; prompt: string }> = [
    { title: 'Brief me on today', prompt: 'Show my morning brief.' },
    { title: 'Review my week', prompt: 'Prepare my weekly review.' },
    { title: 'Draft a project update', prompt: 'Draft a short status update for my project: ' },
    { title: 'Log a win', prompt: 'Add this to my achievements so it lands on my resume: ' },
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
            className="tn-panel mx-auto flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-[14px]"
            style={{ maxWidth: 'calc(var(--chat-max-width) - 48px)', '--station-fill': 'var(--color-surface)' } as CSSProperties}
          >
            <Station line="data" />
            <span className="flex-1 min-w-[200px]" style={{ color: 'var(--color-text-secondary)' }}>
              Connect Gmail, iMessage, Slack and other sources so answers can use your own data.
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
          <div className="flex flex-col justify-end min-h-full mx-auto w-full max-w-[var(--chat-max-width)] px-4 sm:px-6 pt-12 pb-6">
            <div className="px-0.5">
              <h2 className="tn-greeting">{getGreeting()}.</h2>
              <p className="text-[15px] leading-[22px] max-w-[52ch] mt-2" style={{ color: 'var(--color-text-secondary)' }}>
                Friday runs on this computer and keeps track of your projects, deadlines and wins. Pick a starter or type below.
              </p>
              <SuggestionNotice review={() => navigate('/today')} />
            </div>

            <ul className="tn-starters mt-8" aria-label="Starters">
              {starters.map((s) => (
                <li key={s.title}>
                  <button type="button" onClick={() => compose(s.prompt)} className="tn-starter group">
                    <span className="font-semibold text-[15px]" style={{ color: 'var(--color-text)' }}>{s.title}</span>
                    <span className="text-[13px] leading-[18px] line-clamp-2" style={{ color: 'var(--color-text-tertiary)' }}>
                      {s.prompt}
                    </span>
                    <ArrowDown size={14} aria-hidden="true" className="tn-starter-icon" />
                  </button>
                </li>
              ))}
            </ul>

            <nav aria-label="Go to" className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-5 px-0.5 text-[13px]">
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
