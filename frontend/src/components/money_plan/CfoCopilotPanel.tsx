import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Bot,
  CalendarClock,
  ImagePlus,
  Loader2,
  MessageSquareText,
  Send,
  Sparkles,
  Trash2,
} from 'lucide-react';
import {
  api,
  CfoChatMessage,
  Currency,
  formatCompactThbMoney,
  formatTimeInTz,
  MoneyPlanDigest,
  MoneyPlanDigestScheduleStatus,
} from '../../api';
import {
  appendCompressedImages,
  extractClipboardImageFiles,
  MAX_CHAT_IMAGES,
} from '../../utils/chatImages';
import { ChatAttachmentStrip, ChatMessageImages } from '../ChatImageTray';
import { MarkdownRenderer } from '../MarkdownRenderer';
import { CfoDigestCard } from './CfoDigestCard';

interface CfoCopilotPanelProps {
  digests: MoneyPlanDigest[];
  targetNetWorthThb: number;
  targetAge: number;
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  weeklySchedule?: MoneyPlanDigestScheduleStatus;
  isRunningReview: boolean;
  liveChatSyncEvent?: { seq: number; messages: CfoChatMessage[] } | null;
  onRunReview: () => Promise<void>;
  onOpenScheduleSettings: () => void;
  onNotify: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

export const CfoCopilotPanel: React.FC<CfoCopilotPanelProps> = ({
  digests,
  targetNetWorthThb,
  targetAge,
  currency,
  fxRate,
  userTimezone,
  weeklySchedule,
  isRunningReview,
  liveChatSyncEvent,
  onRunReview,
  onOpenScheduleSettings,
  onNotify,
}) => {
  const goalLabel = formatCompactThbMoney(targetNetWorthThb, currency, fxRate);
  const strategyStarters = useMemo(
    () => [
      {
        label: `🎯 Path to ${goalLabel}`,
        prompt: `Look at my exact current status, salary, portfolio, and age. Design a realistic multi-phase life & investing strategy to actually reach my ${goalLabel} goal by Age ${targetAge} — what income jumps, monthly DCA, Core vs. Trading split, and next-12-month focus do I need?`,
      },
      {
        label: '⚡ Run’n Gun Swings',
        prompt:
          'Check my Trading Sleeve, Max Single Swing size, and US brokerage cash right now. Should I save cash first, or give me 1–2 concrete Run’n Gun swing candidates with entry trigger, target price, stop, Reward:Risk ratio, max stop loss $, and TradingView link?',
      },
      {
        label: '🪙 Gold & Diversify',
        prompt:
          'Look at my 4 wealth buckets and US Tech concentration. Should I diversify into Gold (GLD) or non-Tech Core stocks/ETFs right now? Tell me specific tickers and exact THB/USD amounts for next month.',
      },
      {
        label: '🧮 15% vs 3% PVD',
        prompt:
          'Run the exact baht-for-baht call on my Thai income tax and PVD right now: should I keep my current PVD %, drop employee PVD to 3% while keeping employer match and invest in US stocks, or pair it with Thai ESG to stay under the next tax cliff?',
      },
    ],
    [goalLabel, targetAge]
  );

  const [panelTab, setPanelTab] = useState<'chat' | 'pulses'>('chat');
  const [messages, setMessages] = useState<CfoChatMessage[]>([]);
  const [isLoadingChat, setIsLoadingChat] = useState(true);
  const [isSending, setIsSending] = useState(false);
  const [inputText, setInputText] = useState('');
  const [attachedImages, setAttachedImages] = useState<string[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    api
      .getCfoChat(60)
      .then((res) => {
        if (active) setMessages(res.messages || []);
      })
      .catch(() => {
        // ignore initial load error
      })
      .finally(() => {
        if (active) setIsLoadingChat(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (liveChatSyncEvent && Array.isArray(liveChatSyncEvent.messages)) {
      setMessages(liveChatSyncEvent.messages);
    }
  }, [liveChatSyncEvent]);

  useEffect(() => {
    if (panelTab === 'chat') {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [messages.length, isSending, panelTab]);

  const handleAttachFiles = async (files: FileList | File[] | null) => {
    const { images, warning } = await appendCompressedImages(attachedImages, files);
    setAttachedImages(images);
    if (warning) onNotify('amber', warning);
  };

  const handlePaste = async (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = extractClipboardImageFiles(e.clipboardData);
    if (pasted.length > 0) {
      e.preventDefault();
      await handleAttachFiles(pasted);
    }
  };

  const handleSend = async (rawText?: string) => {
    const text = (rawText ?? inputText).trim();
    const imagesToSend = rawText ? [] : attachedImages;
    if ((!text && imagesToSend.length === 0) || isSending) return;
    if (!rawText) {
      setInputText('');
      setAttachedImages([]);
    }

    const optimisticUser: CfoChatMessage = {
      id: -Date.now(),
      role: 'user',
      channel: 'web',
      content:
        text ||
        (imagesToSend.length === 1
          ? 'Attached chart/image'
          : `Attached ${imagesToSend.length} images`),
      images: imagesToSend,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimisticUser]);
    setIsSending(true);
    try {
      const res = await api.sendCfoChat(text, imagesToSend);
      setMessages(res.messages || []);
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticUser.id));
      if (!rawText) {
        setInputText(text);
        setAttachedImages(imagesToSend);
      }
      onNotify(
        'rose',
        err instanceof Error ? err.message : 'Could not reach Personal Strategist.'
      );
    } finally {
      setIsSending(false);
    }
  };

  const handleClear = async () => {
    if (messages.length === 0 || isSending) return;
    try {
      await api.clearCfoChat();
      setMessages([]);
      onNotify('amber', 'Co-Pilot chat cleared.');
    } catch {
      onNotify('rose', 'Failed to clear chat.');
    }
  };

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/80 shadow-xl overflow-hidden xl:sticky xl:top-[76px] xl:h-[calc(100dvh-96px)]">
      {/* Header + Sub-Tab Switcher */}
      <div className="shrink-0 border-b border-slate-800/90 bg-slate-950/75 px-4 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 shrink-0">
              <Bot className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-bold text-white truncate">Personal Strategy Co-Pilot</h2>
              <p className="text-[11px] text-slate-400 truncate">
                Knows your Money Plan, US port, Thai tax &amp; live quotes
              </p>
            </div>
          </div>

          {panelTab === 'chat' && messages.length > 0 && (
            <button
              type="button"
              onClick={handleClear}
              disabled={isSending}
              title="Clear conversation"
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-800 hover:text-rose-300 transition"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {/* Sub-Tabs: Strategist Chat vs Weekly Pulses */}
        <div className="mt-3 grid grid-cols-2 rounded-xl border border-slate-800 bg-slate-900 p-1 text-xs font-bold">
          <button
            type="button"
            onClick={() => setPanelTab('chat')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 transition ${
              panelTab === 'chat'
                ? 'bg-slate-800 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <MessageSquareText className="h-3.5 w-3.5 text-emerald-400" />
            <span>Strategist Chat</span>
          </button>
          <button
            type="button"
            onClick={() => setPanelTab('pulses')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 transition ${
              panelTab === 'pulses'
                ? 'bg-slate-800 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <CalendarClock className="h-3.5 w-3.5 text-sky-400" />
            <span>Weekly Pulses{digests.length > 0 ? ` (${digests.length})` : ''}</span>
          </button>
        </div>
      </div>

      {/* Tab 1: Always-Unlocked Interactive Strategist Chat */}
      {panelTab === 'chat' ? (
        <>
          <div className="flex-1 min-h-[320px] overflow-y-auto px-4 py-4 space-y-3.5">
            {isLoadingChat ? (
              <div className="flex h-32 items-center justify-center text-xs text-slate-400 gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-emerald-400" />
                <span>Loading conversation...</span>
              </div>
            ) : messages.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/60 p-4 space-y-3">
                <div className="flex items-center gap-2 text-xs font-bold text-emerald-300">
                  <Sparkles className="h-4 w-4" />
                  <span>I do, he assists — talk strategy anytime</span>
                </div>
                <p className="text-xs text-slate-400 leading-relaxed">
                  Ask how to bend your curve to{' '}
                  <strong className="text-slate-200">
                    {goalLabel} by Age {targetAge}
                  </strong>
                  , whether to get more aggressive with{' '}
                  <strong className="text-slate-200">Run&apos;n Gun swings</strong>, how much{' '}
                  <strong className="text-slate-200">Gold (GLD)</strong> or non-Tech Core to buy,
                  paste a <strong className="text-slate-200">chart screenshot</strong>, or run your{' '}
                  <strong className="text-slate-200">15% vs 3% PVD</strong> call. Also works on LINE
                  via{' '}
                  <code className="rounded bg-slate-800 px-1 py-0.5 text-emerald-300">
                    !plan &lt;question&gt;
                  </code>
                  .
                </p>
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}
                >
                  <div
                    className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 text-xs sm:text-[13px] leading-relaxed ${
                      m.role === 'user'
                        ? 'bg-emerald-500/20 border border-emerald-500/35 text-emerald-50'
                        : 'bg-slate-950/90 border border-slate-800 text-slate-200'
                    }`}
                  >
                    {m.role === 'user' && <ChatMessageImages images={m.images} />}
                    {m.role === 'assistant' ? (
                      <MarkdownRenderer content={m.content} />
                    ) : (
                      <p className="whitespace-pre-wrap">{m.content}</p>
                    )}
                  </div>
                  <div className="mt-1 px-1 text-[10px] font-mono text-slate-500">
                    {m.channel === 'line' ? 'LINE · ' : ''}
                    {formatTimeInTz(m.created_at, userTimezone)}
                  </div>
                </div>
              ))
            )}

            {isSending && (
              <div className="flex items-start">
                <div className="inline-flex items-center gap-2 rounded-2xl border border-slate-800 bg-slate-950/90 px-3.5 py-2.5 text-xs text-emerald-300">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Checking your status, Thai tax &amp; live market prices...</span>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* 1-Click Strategy Starters + Composer */}
          <div className="shrink-0 border-t border-slate-800/90 bg-slate-950/85 p-3 space-y-2.5">
            <div className="flex flex-wrap gap-1.5">
              {strategyStarters.map((s) => (
                <button
                  key={s.label}
                  type="button"
                  disabled={isSending}
                  onClick={() => handleSend(s.prompt)}
                  className="rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-300 hover:border-emerald-500/40 hover:text-emerald-300 disabled:opacity-45 transition"
                >
                  {s.label}
                </button>
              ))}
            </div>

            <ChatAttachmentStrip
              images={attachedImages}
              disabled={isSending}
              onRemove={(idx) =>
                setAttachedImages((prev) => prev.filter((_, i) => i !== idx))
              }
            />

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void handleSend();
              }}
              className="rounded-xl border border-slate-700 bg-slate-900 focus-within:border-emerald-500 transition overflow-hidden"
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                multiple
                className="hidden"
                onChange={(e) => {
                  void handleAttachFiles(e.target.files);
                  e.target.value = '';
                }}
              />
              <textarea
                rows={2}
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onPaste={(e) => void handlePaste(e)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                placeholder={`Ask how to reach ${goalLabel}, compare swings, or paste a chart screenshot...`}
                className="block w-full resize-none bg-transparent px-3 pt-2.5 pb-1.5 text-xs sm:text-[13px] text-white placeholder-slate-500 focus:outline-none"
              />
              <div className="flex items-center justify-between gap-2 border-t border-slate-800/80 px-2.5 py-1.5">
                <button
                  type="button"
                  disabled={isSending || attachedImages.length >= MAX_CHAT_IMAGES}
                  onClick={() => fileInputRef.current?.click()}
                  title="Attach chart screenshot or image (or paste with Ctrl+V)"
                  className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold text-slate-300 hover:bg-slate-800 hover:text-emerald-300 disabled:opacity-40 transition"
                >
                  <ImagePlus className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    {attachedImages.length > 0
                      ? `Image (${attachedImages.length}/${MAX_CHAT_IMAGES})`
                      : 'Image'}
                  </span>
                </button>
                <button
                  type="submit"
                  disabled={isSending || (!inputText.trim() && attachedImages.length === 0)}
                  aria-label="Send message"
                  className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-40 transition"
                >
                  {isSending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <>
                      <span>Send</span>
                      <Send className="h-3.5 w-3.5" />
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </>
      ) : (
        <div className="flex-1 overflow-y-auto p-3.5">
          <CfoDigestCard
            digests={digests}
            currency={currency}
            fxRate={fxRate}
            userTimezone={userTimezone}
            weeklySchedule={weeklySchedule}
            isRunning={isRunningReview}
            onRunReview={onRunReview}
            onOpenScheduleSettings={onOpenScheduleSettings}
          />
        </div>
      )}
    </div>
  );
};
