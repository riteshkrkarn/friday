// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useState, useRef, useCallback, useEffect, type CSSProperties } from 'react';
import { Send, Square } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, generateId } from '../../lib/store';
import { streamChat, streamResearch } from '../../lib/sse';
import { antigravityCommand, askAntigravity } from '../../lib/antigravity';
import { interruptedChatMessage } from '../../lib/chat-interruption';
import {
  clearPendingChatRetry, readPendingChatRetry, savePendingChatRetry,
  type PendingChatRetry,
} from '../../lib/chat-retry';
import { fetchSavings, getBase, authHeaders } from '../../lib/api';
import { listConnectors, getSyncStatus } from '../../lib/connectors-api';
import { parseStep, specialistNames } from './SpecialistProgress';
import { validReview } from '../../lib/plan-review';
import { operationName } from './ToolProgress';
import { serializeToolCallArguments } from '../../lib/tool-call';
import {
  engineFromCompletionChunk,
  resolveChatEngine,
} from '../../lib/chat-telemetry';
import { MicButton } from './MicButton';
import { Station } from '../transit';
import { useSpeech } from '../../hooks/useSpeech';
import type {
  ChatMessage,
  MessageTelemetry,
  ResearchSearchTrace,
  ResearchSource,
  TokenUsage,
  ToolCallInfo,
} from '../../types';

// While Deep Research is toggled on, poll connected sources for sync
// progress so we can surface "Searching over N items, sync in progress"
// next to the toggle. Polling is gated on `enabled` so toggling DR off
// stops the network chatter immediately.
function useResearchCorpusSync(enabled: boolean): {
  syncing: boolean;
  itemsSynced: number;
} {
  const [state, setState] = useState({ syncing: false, itemsSynced: 0 });

  useEffect(() => {
    if (!enabled) {
      setState({ syncing: false, itemsSynced: 0 });
      return;
    }
    let cancelled = false;

    const poll = async () => {
      try {
        const list = await listConnectors();
        const connected = list.filter((c) => c.connected);
        if (connected.length === 0) {
          if (!cancelled) setState({ syncing: false, itemsSynced: 0 });
          return;
        }
        const results = await Promise.all(
          connected.map(async (c) => {
            try {
              return await getSyncStatus(c.connector_id);
            } catch {
              return null;
            }
          }),
        );
        let syncing = false;
        let itemsSynced = 0;
        for (const r of results) {
          if (!r) continue;
          if (r.state === 'syncing') syncing = true;
          itemsSynced += r.items_synced ?? 0;
        }
        if (!cancelled) setState({ syncing, itemsSynced });
      } catch {
        // Network blip: leave previous state intact.
      }
    };

    poll();
    const interval = setInterval(poll, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [enabled]);

  return state;
}

export function InputArea() {
  const [input, setInput] = useState('');
  const [pendingRetry, setPendingRetry] = useState<PendingChatRetry | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const activeId = useAppStore((s) => s.activeId);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const streamState = useAppStore((s) => s.streamState);
  const messages = useAppStore((s) => s.messages);
  const speechEnabled = useAppStore((s) => s.settings.speechEnabled);
  const maxTokens = useAppStore((s) => s.settings.maxTokens);
  const temperature = useAppStore((s) => s.settings.temperature);
  const createConversation = useAppStore((s) => s.createConversation);
  const addMessage = useAppStore((s) => s.addMessage);
  const updateLastAssistant = useAppStore((s) => s.updateLastAssistant);
  const setStreamState = useAppStore((s) => s.setStreamState);
  const resetStream = useAppStore((s) => s.resetStream);
  const modelLoading = useAppStore((s) => s.modelLoading);
  const deepResearch = useAppStore((s) => s.deepResearch);
  const setDeepResearch = useAppStore((s) => s.setDeepResearch);
  const delegating = antigravityCommand.test(input.trimStart());
  const corpusSync = useResearchCorpusSync(deepResearch && !delegating);
  const isCurrentChatStreaming = streamState.isStreaming && streamState.conversationId === activeId;

  const {
    state: speechState,
    error: speechError,
    available: speechAvailable,
    startRecording,
    stopRecording,
  } = useSpeech();

  // Abort in-flight stream when the user switches models mid-generation.
  // This prevents errors from trying to continue a stream with a stale model.
  const prevModelRef = useRef(selectedModel);
  useEffect(() => {
    if (prevModelRef.current !== selectedModel && streamState.isStreaming) {
      abortRef.current?.abort();
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    }
    prevModelRef.current = selectedModel;
  }, [selectedModel, streamState.isStreaming]);

  useEffect(() => {
    setPendingRetry((current) => current?.conversationId === activeId
      ? current
      : activeId ? readPendingChatRetry(activeId) : null);
  }, [activeId]);

  const micDisabled = !speechEnabled || !speechAvailable || streamState.isStreaming;
  const micReason: 'not-enabled' | 'no-backend' | 'streaming' | undefined =
    !speechEnabled ? 'not-enabled'
    : !speechAvailable ? 'no-backend'
    : streamState.isStreaming ? 'streaming'
    : undefined;

  useEffect(() => {
    if (speechError) {
      toast.error(speechError, { duration: 8000 });
    }
  }, [speechError]);

  const handleMicClick = useCallback(async () => {
    if (speechState === 'recording') {
      try {
        const text = await stopRecording();
        if (text) {
          setInput((prev) => (prev ? prev + ' ' + text : text));
        }
      } catch {
        // Error is captured in useSpeech
      }
    } else {
      await startRecording();
    }
  }, [speechState, startRecording, stopRecording]);

  // Local starters, plan adjustments and Today all draft an ordinary chat turn.
  useEffect(() => {
    const onCompose = (e: Event) => {
      const text = (e as CustomEvent<string>).detail;
      if (typeof text !== 'string') return;
      setDeepResearch(false);
      setInput(text);
      requestAnimationFrame(() => {
        const el = textareaRef.current;
        if (!el) return;
        el.focus();
        el.setSelectionRange(text.length, text.length);
      });
    };
    const onReview = () => {
      const prompt = 'Review this code for bugs and edge cases. Suggest fixes and tests.\n\n';
      setDeepResearch(false);
      setInput(current => current.startsWith(prompt) ? current : prompt + current);
      requestAnimationFrame(() => textareaRef.current?.focus());
    };
    window.addEventListener('friday:compose', onCompose);
    window.addEventListener('friday:code-review', onReview);
    return () => {
      window.removeEventListener('friday:compose', onCompose);
      window.removeEventListener('friday:code-review', onReview);
    };
  }, [setDeepResearch]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
  }, [input]);

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const sendMessage = useCallback(async (retry?: PendingChatRetry) => {
    const content = retry?.content ?? input.trim();
    const requestModel = retry?.model ?? selectedModel;
    const isAntigravity = antigravityCommand.test(content);
    const isResearch = !retry && deepResearch && !isAntigravity;
    const question = isAntigravity ? content.replace(antigravityCommand, '').trim() : '';
    if (isAntigravity && !question) {
      toast.error('Add a public question after /agy.');
      return;
    }
    if (retry && retry.conversationId !== activeId) return;
    if (retry && typeof retry.expiresAt === 'number' && retry.expiresAt <= Date.now()) {
      clearPendingChatRetry(retry.conversationId);
      setPendingRetry(null);
      toast.error('This retry has expired. Please start a new request after checking your results.');
      return;
    }
    if (!content || streamState.isStreaming) return;
    if (!requestModel && !isAntigravity) {
      toast.error('Choose a model first');
      return;
    }

    if (!retry) setInput('');

    let convId = activeId;
    if (!convId) {
      convId = createConversation(requestModel);
    }

    const userMsg: ChatMessage = {
      id: generateId(),
      role: 'user',
      isAntigravity: isAntigravity || undefined,
      content,
      timestamp: Date.now(),
    };
    addMessage(convId, userMsg);

    // Build API messages before adding assistant placeholder
    const currentMessages = useAppStore.getState().messages;
    // Delegations are standalone in both directions, including blocked questions.
    const apiMessages = isAntigravity ? [] : retry?.messages ?? currentMessages.filter(m => !m.isAntigravity).map((m) => ({
      role: m.role,
      content: m.role === 'assistant' && m.content.trimStart().startsWith('**Tool result**')
        ? 'I used a connected tool. Recheck access for follow-ups.'
        : m.role === 'assistant' && m.content.trimStart().startsWith('**Connected sources**')
        ? 'I searched connected sources. Recheck them for follow-ups.'
        : m.content,
      timestamp_ms: m.timestamp,
    }));
    let pending: PendingChatRetry | null = isResearch || isAntigravity ? null : retry ?? {
      conversationId: convId,
      requestId: crypto.randomUUID(),
      content,
      model: requestModel,
      messages: apiMessages,
      temperature,
      maxTokens,
      conversationScoped: true,
    };
    if (pending) {
      pending = savePendingChatRetry(pending);
      setPendingRetry(pending);
      if (!pending) return;
    }

    const assistantMsg: ChatMessage = {
      id: generateId(),
      role: 'assistant',
      content: '',
      timestamp: Date.now(),
      isResearch: isResearch || undefined,
      isAntigravity: isAntigravity || undefined,
    };
    addMessage(convId, assistantMsg);

    // Start streaming
    const startTime = Date.now();
    const timer = setInterval(() => {
      setStreamState({ elapsedMs: Date.now() - startTime });
    }, 100);
    timerRef.current = timer;

    const controller = new AbortController();
    abortRef.current = controller;

    let accumulatedContent = '';
    let review: ChatMessage['review'];
    let skillPreview: string | undefined;
    let replyPreview: string | undefined;
    let replyComplete = false;
    let usage: TokenUsage | undefined;
    let complexity: { score: number; tier: string; suggested_max_tokens: number } | undefined;
    let routedEngine: string | undefined = isAntigravity ? 'antigravity' : undefined;
    let routedModel = isAntigravity ? 'Antigravity CLI' : requestModel;
    let uncertainOutcome = false;
    const toolCalls: ToolCallInfo[] = [];
    const researchTraces: ResearchSearchTrace[] = [];
    const researchSourcesByRef = new Map<number, ResearchSource>();
    const flushSources = () =>
      Array.from(researchSourcesByRef.values()).sort((a, b) => a.ref - b.ref);
    let lastFlush = 0;
    let ttftMs: number | undefined;

    setStreamState({
      conversationId: convId,
      isStreaming: true,
      phase: isAntigravity ? 'Researching with Antigravity...' : isResearch ? 'Researching...' : 'Generating...',
      elapsedMs: 0,
      activeToolCalls: [],
      content: '',
    });
    useAppStore.getState().addLogEntry({
      timestamp: Date.now(),
      level: 'info',
      category: 'chat',
      message: isAntigravity ? 'Public research with Antigravity' : isResearch
        ? `Research: "${content.slice(0, 80)}${content.length > 80 ? '...' : ''}"`
        : `Request: "${content.slice(0, 80)}${content.length > 80 ? '...' : ''}" → ${requestModel}`,
    });

    try {
      if (isAntigravity) {
        const answer = await askAntigravity(question, controller.signal);
        accumulatedContent = '**Antigravity**\n\n' + answer;
      } else if (isResearch) {
        for await (const ev of streamResearch(
          content,
          requestModel,
          controller.signal,
        )) {
          if (ev.type === 'search_call') {
            const trace: ResearchSearchTrace = {
              id: generateId(),
              query: ev.arguments?.query ?? '',
              person: ev.arguments?.person,
              timeRange: ev.arguments?.time_range,
              status: 'pending',
            };
            researchTraces.push(trace);
            setStreamState({ phase: `Searching: ${trace.query}` });
            updateLastAssistant(
              convId,
              accumulatedContent,
              undefined,
              undefined,
              undefined,
              undefined,
              [...researchTraces],
              flushSources(),
            );
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(),
              level: 'info',
              category: 'tool',
              message: `Search: "${trace.query}"${trace.person ? ` (person: ${trace.person})` : ''}`,
            });
          } else if (ev.type === 'search_result') {
            const pending = [...researchTraces].reverse().find((t) => t.status === 'pending');
            if (pending) {
              pending.status = 'complete';
              pending.numHits = ev.num_hits;
              pending.topTitles = ev.top_titles;
            }
            if (ev.sources) {
              for (const src of ev.sources) {
                if (src && typeof src.ref === 'number' && !researchSourcesByRef.has(src.ref)) {
                  researchSourcesByRef.set(src.ref, src);
                }
              }
            }
            updateLastAssistant(
              convId,
              accumulatedContent,
              undefined,
              undefined,
              undefined,
              undefined,
              [...researchTraces],
              flushSources(),
            );
          } else if (ev.type === 'synthesis') {
            if (!ttftMs) ttftMs = Date.now() - startTime;
            accumulatedContent += ev.text;
            setStreamState({ content: accumulatedContent, phase: '' });
            const now = Date.now();
            if (now - lastFlush >= 80) {
              updateLastAssistant(
                convId,
                accumulatedContent,
                undefined,
                undefined,
                undefined,
                undefined,
                [...researchTraces],
                flushSources(),
              );
              lastFlush = now;
            }
          } else if (ev.type === 'system_metrics') {
            // Live GPU sample: feed straight to the System panel so Power
            // (W) and Energy (kJ) tick up in real time as the agent runs.
            useAppStore.getState().setLiveEnergy({
              power_w: ev.power_w,
              energy_j: ev.energy_j,
              duration_s: ev.duration_s,
            });
          } else if (ev.type === 'error') {
            // Backend setup/worker failure (Ollama down, planner model
            // missing, KnowledgeStore locked, etc.). Without surfacing the
            // message, the user sees only the generic "No response was
            // generated" fallback and has no way to self-diagnose.
            const msg = ev.message || 'Research failed (no detail provided)';
            accumulatedContent = accumulatedContent
              ? `${accumulatedContent}\n\n**Research stopped:** ${msg}`
              : `**Research failed:** ${msg}`;
            setStreamState({ content: accumulatedContent, phase: '' });
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(),
              level: 'error',
              category: 'chat',
              message: `Deep Research error: ${msg}`,
            });
            toast.error(msg, { duration: 8000 });
          } else if (ev.type === 'done') {
            if (ev.usage) {
              usage = {
                prompt_tokens: ev.usage.prompt_tokens ?? 0,
                completion_tokens: ev.usage.completion_tokens ?? 0,
                total_tokens:
                  ev.usage.total_tokens ??
                  (ev.usage.prompt_tokens ?? 0) +
                    (ev.usage.completion_tokens ?? 0),
              };
              // Optimistically roll this research turn into the session
              // counters so the Session panel updates the moment the
              // stream finishes, regardless of how /v1/savings aggregates
              // research telemetry server-side.
              useAppStore.getState().incrementSavings(usage);
            }
            // Hold the final live numbers visible for a beat so the panel
            // doesn't flash to 0 between the SSE close and the next
            // /v1/telemetry/energy poll picking up the persisted record.
            window.setTimeout(() => {
              useAppStore.getState().setLiveEnergy(null);
            }, 1500);
            break;
          }
        }
      } else {
      for await (const sseEvent of streamChat(
        { model: requestModel, messages: apiMessages, stream: true,
          temperature: pending!.temperature, max_tokens: pending!.maxTokens || undefined, request_id: pending!.requestId,
          conversation_id: pending!.conversationScoped ? pending!.conversationId : undefined },
        controller.signal,
      )) {
        const eventName = sseEvent.event;

        if (eventName === 'agent_turn_start') {
          setStreamState({ phase: 'Agent thinking...' });
        } else if (eventName === 'inference_start') {
          setStreamState({ phase: 'Generating...' });
          useAppStore.getState().addLogEntry({
            timestamp: Date.now(), level: 'info', category: 'chat',
            message: `Generating with ${requestModel}...`,
          });
        } else if (eventName === 'specialist_progress') {
          const step = parseStep(sseEvent.data);
          if (!step) continue;
          useAppStore.getState().recordSpecialist(convId, step);
          if (step.status === 'running') setStreamState({ phase: specialistNames[step.role] });
          else if (step.status !== 'complete') uncertainOutcome = true;
        } else if (eventName === 'tool_call_start') {
          try {
            const data = JSON.parse(sseEvent.data);
            if (typeof data.tool !== 'string') continue;
            const tc: ToolCallInfo = {
              operation: typeof data.operation === 'string' ? data.operation : undefined,
              id: typeof data.id === 'string' ? data.id : generateId(),
              tool: data.tool,
              arguments: serializeToolCallArguments(data.arguments),
              status: 'running',
            };
            toolCalls.push(tc);
            setStreamState({
              phase: operationName(tc) + '...',
              activeToolCalls: [...toolCalls],
            });
            updateLastAssistant(convId, accumulatedContent, [...toolCalls]);
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(), level: 'info', category: 'tool',
              message: `Calling ${data.tool}(${serializeToolCallArguments(data.arguments)})`,
            });
          } catch {}
        } else if (eventName === 'request_interrupted') {
          uncertainOutcome = true;
        } else if (eventName === 'tool_result') {
          try {
            const data = JSON.parse(sseEvent.data);
            if (typeof data.tool !== 'string' || !['success', 'failure', 'unknown'].includes(data.status)) {
              continue;
            }
            if (data.status !== 'success') uncertainOutcome = true;
            const tc = toolCalls.find((call) =>
              typeof data.id === 'string' && call.id === data.id && call.status === 'running',
            );
            const result = data.status === 'unknown'
              ? 'The action timed out. Its final outcome is unknown.'
              : data.reused
                ? 'Reused an earlier result; no new action was performed.'
                : data.status === 'failure' ? 'The tool reported a problem.' : undefined;
            if (tc) {
              tc.status = data.status === 'success' ? 'success' : 'error';
              tc.result = result;
              tc.reused = data.reused === true;
              tc.unknownOutcome = data.status === 'unknown';
            } else {
              toolCalls.push({
                id: typeof data.id === 'string' ? data.id : generateId(),
                tool: data.tool,
                arguments: '',
                status: data.status === 'success' ? 'success' : 'error',
                reused: data.reused === true,
                unknownOutcome: data.status === 'unknown',
                result,
              });
            }
            setStreamState({ phase: 'Generating...', activeToolCalls: [...toolCalls] });
            updateLastAssistant(convId, accumulatedContent, [...toolCalls]);
          } catch {}
        } else if (eventName === 'tool_call_end') {
          try {
            const data = JSON.parse(sseEvent.data);
            const tc = toolCalls.find(
              (t) => t.tool === data.tool && t.status === 'running',
            );
            if (tc) {
              tc.status = data.success ? 'success' : 'error';
              tc.latency = data.latency;
              tc.result = data.result;
            }
            setStreamState({
              phase: 'Generating...',
              activeToolCalls: [...toolCalls],
            });
            updateLastAssistant(convId, accumulatedContent, [...toolCalls]);
          } catch {}
        } else {
          try {
            const data = JSON.parse(sseEvent.data);
            const delta = data.choices?.[0]?.delta;
            if (data.usage) usage = data.usage;
            if (data.complexity) complexity = data.complexity;
            routedEngine = engineFromCompletionChunk(data) ?? routedEngine;
            if (typeof data.model === 'string' && data.model) routedModel = data.model;
            if (delta?.content) {
              if (validReview(data.review)) review = data.review;
              if (typeof data.reply_preview === 'string' && /^[\w-]{32}$/.test(data.reply_preview)
                && delta.content.startsWith('**Connected sources**')) replyPreview = data.reply_preview;
              if (typeof data.skill_preview === 'string' && /^[\w-]{32}$/.test(data.skill_preview)) {
                skillPreview = data.skill_preview;
              }
              if (!ttftMs) ttftMs = Date.now() - startTime;
              accumulatedContent += delta.content;
              setStreamState({ content: accumulatedContent, phase: '' });

              const now = Date.now();
              // Commit the full report and its verified summary together.
              if (!review && !skillPreview && !replyPreview && now - lastFlush >= 80) {
                updateLastAssistant(
                  convId,
                  accumulatedContent,
                  toolCalls.length > 0 ? [...toolCalls] : undefined,
                );
                lastFlush = now;
              }
            }
            if (data.choices?.[0]?.finish_reason === 'stop') {
              replyComplete = true;
              break;
            }
          } catch {}
        }
      }
      }
    } catch (err: any) {
      uncertainOutcome = !isAntigravity;
      if (isAntigravity) {
        accumulatedContent = '**Antigravity**\n\n' + (err.name === 'AbortError'
          ? 'Research stopped.' : err.message || 'Research failed. Check your local CLI.');
      } else if (err.name === 'AbortError') {
        accumulatedContent = interruptedChatMessage(accumulatedContent, true, isResearch);
      } else {
        const errMsg = err?.message || String(err);
        accumulatedContent = interruptedChatMessage(
          accumulatedContent || `Error: ${errMsg}`,
          false,
          isResearch,
        );
        useAppStore.getState().addLogEntry({
          timestamp: Date.now(), level: 'error', category: 'chat',
          message: `Stream error: ${errMsg}`,
        });
      }
      // If we tore out mid-research, make sure the live System panel
      // numbers don't get stuck on the last sample.
      useAppStore.getState().setLiveEnergy(null);
    } finally {
      for (const call of toolCalls) {
        if (call.status === 'running') {
          uncertainOutcome = true;
          call.status = 'error';
          call.unknownOutcome = true;
          call.result = 'The final outcome is unknown. Check the result before retrying.';
        }
      }
      if (pending && !uncertainOutcome) {
        clearPendingChatRetry(convId);
        if (useAppStore.getState().activeId === convId) setPendingRetry(null);
      }
      if (!accumulatedContent) {
        accumulatedContent = 'No response was generated. Please try again.';
      }
      const totalMs = Date.now() - startTime;
      const appState = useAppStore.getState();
      const selectedOwner = appState.models.find((m) => m.id === requestModel)?.owned_by;
      const engineLabel = resolveChatEngine({
        routedEngine,
        serverEngine: appState.serverInfo?.engine,
        selectedModel: requestModel,
        selectedOwner,
      });
      const telemetry: MessageTelemetry = {
        engine: engineLabel,
        model_id: routedModel,
        total_ms: totalMs,
        ttft_ms: ttftMs,
        tokens_per_sec: usage?.completion_tokens
          ? usage.completion_tokens / (totalMs / 1000)
          : undefined,
        complexity_score: complexity?.score,
        complexity_tier: complexity?.tier,
        suggested_max_tokens: complexity?.suggested_max_tokens,
      };
      // Check if the response has digest audio available (only when the reply looks like a digest/briefing)
      let audioMeta: { url: string } | undefined;
      const lowerContent = accumulatedContent.toLowerCase();
      if (!isAntigravity && (lowerContent.includes('digest') || lowerContent.includes('morning brief'))) {
        try {
          const digestRes = await fetch(`${getBase()}/api/digest`, { headers: authHeaders() });
          if (digestRes.ok) {
            const digest = await digestRes.json();
            if (digest.audio_available) {
              audioMeta = { url: `${getBase()}/api/digest/audio` };
            }
          }
        } catch {
          // Not a digest response or server unavailable: skip
        }
      }

      updateLastAssistant(
        convId,
        accumulatedContent,
        toolCalls.length > 0 ? toolCalls : undefined,
        usage,
        telemetry,
        audioMeta,
        researchTraces.length > 0 ? researchTraces : undefined,
        researchSourcesByRef.size > 0 ? flushSources() : undefined,
        uncertainOutcome,
        uncertainOutcome ? undefined : review,
        uncertainOutcome ? undefined : skillPreview,
        !replyComplete || uncertainOutcome ? undefined : replyPreview,
      );
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      resetStream();
      useAppStore.getState().addLogEntry({
        timestamp: Date.now(), level: 'info', category: 'chat',
        message: `Response: ${accumulatedContent.length} chars`,
      });
      abortRef.current = null;

      // Research path updates session counters optimistically from the
      // `done` event's usage payload: re-fetching here would overwrite
      // it with a potentially stale snapshot if the server's research
      // telemetry hasn't been merged into /v1/savings yet.
      if (!isResearch && !isAntigravity) {
        fetchSavings()
          .then((data) => useAppStore.getState().setSavings(data))
          .catch(() => {});
      }
    }
  }, [
    input,
    activeId,
    selectedModel,
    streamState.isStreaming,
    createConversation,
    addMessage,
    updateLastAssistant,
    setStreamState,
    resetStream,
    deepResearch,
    temperature,
    maxTokens,
  ]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  return (
    <div className="px-4 sm:px-6 pb-4 pt-2 w-full mx-auto" style={{ maxWidth: 'var(--chat-max-width)' }}>
      {deepResearch && corpusSync.syncing && corpusSync.itemsSynced > 0 && (
        <div
          className="mb-1.5 text-[12px] leading-snug tn-mono"
          style={{ color: 'var(--color-text-secondary)' }}
        >
          Searching over{' '}
          <span key={corpusSync.itemsSynced} className="sync-bump" style={{ color: 'var(--color-text)' }}>
            {corpusSync.itemsSynced.toLocaleString()}
          </span>{' '}
          items, sync in progress.
        </div>
      )}
      {pendingRetry && pendingRetry.conversationId === activeId && !streamState.isStreaming && (
        <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]" style={{ color: 'var(--color-text-secondary)' }}>
          <span>Check completed actions first. Retry reuses available findings and skips unverified actions.</span>
          <button type="button" className="tn-btn tn-btn-sm" disabled={modelLoading}
            onClick={() => void sendMessage(pendingRetry)}>
            Retry request
          </button>
          {selectedModel && selectedModel !== pendingRetry.model && (
            <button type="button" className="tn-btn tn-btn-sm" disabled={modelLoading}
              onClick={() => void sendMessage({ ...pendingRetry, model: selectedModel })}>
              Retry using {selectedModel}
            </button>
          )}
        </div>
      )}
      <div className="tn-composer">
        <textarea
          ref={textareaRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={selectedModel ? 'Ask Friday anything…' : 'Choose a model to start…'}
          rows={1}
          aria-label="Message"
          className="block w-full bg-transparent outline-none resize-none text-[15px] leading-[22px] px-4 pt-4 pb-2"
          style={{ color: 'var(--color-text)', maxHeight: '200px' }}
          disabled={streamState.isStreaming || modelLoading}
        />
        {delegating && <p className="px-4 pb-2 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
          Only this public question goes to Google. Leave out personal details and links.
        </p>}
        <div className="flex flex-wrap items-center gap-2 px-3 pb-3 pt-1">
          <button
            type="button"
            onClick={() => setDeepResearch(!deepResearch)}
            disabled={streamState.isStreaming || delegating}
            aria-pressed={deepResearch && !delegating}
            className="tn-btn tn-btn-sm tn-toggle"
            style={{ '--station-fill': 'var(--color-surface)' } as CSSProperties}
            title={deepResearch ? 'Deep Research: on' : 'Deep Research: off'}
          >
            <Station line="data" state={deepResearch && !delegating ? 'current' : 'open'} size={12} />
            <span>Deep Research</span>
          </button>

          <button
            type="button"
            disabled={streamState.isStreaming}
            aria-pressed={delegating}
            className="tn-btn tn-btn-sm tn-toggle"
            style={{ '--station-fill': 'var(--color-surface)' } as CSSProperties}
            title="Ask Google Antigravity one public research question (/agy)"
            onClick={() => {
              setDeepResearch(false);
              setInput(delegating ? input.trimStart().replace(antigravityCommand, '') : '/agy ' + input);
              textareaRef.current?.focus();
            }}
          >
            <Station line="tools" state={delegating ? 'current' : 'open'} size={12} />
            <span>Antigravity</span>
          </button>

          <MicButton
            state={speechState}
            onClick={handleMicClick}
            disabled={micDisabled}
            reason={micReason}
          />

          <span className="flex-1" />

          {isCurrentChatStreaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="tn-btn tn-btn-invert shrink-0"
              title="Stop generating"
              aria-label="Stop generating"
            >
              <Square size={12} fill="currentColor" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void sendMessage()}
              disabled={streamState.isStreaming || !input.trim() || modelLoading || (!selectedModel && !delegating)}
              title={delegating ? 'Send to Antigravity' : selectedModel ? 'Send message (Enter)' : 'Choose a model first'}
              className="tn-btn tn-btn-primary shrink-0"
              aria-label="Send message"
            >
              <span>Send</span>
              <Send size={14} />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
