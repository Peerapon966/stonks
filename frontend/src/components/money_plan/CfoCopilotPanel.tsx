import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bot, CalendarClock, Loader2, MessageSquareText, Sparkles, Trash2 } from '../icons';
import {
  api,
  CfoChatMessage,
  Currency,
  formatCompactThbMoney,
  formatTimeInTz,
  MoneyPlanDigest,
  MoneyPlanDigestScheduleStatus,
} from '../../api';
import { ChatComposer } from '../ChatComposer';
import { ChatMessageImages } from '../ChatImageTray';
import { MarkdownRenderer } from '../MarkdownRenderer';
import { SegmentedControl } from '../ui';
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

  useEffect(() => {
    let active = true;
    api
      .getCfoChat(60)
      .then((res) => {
        if (active) setMessages(res.messages || []);
      })
      .catch(() => {})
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
      <div className="shrink-0 border-b border-slate-800/90 bg-slate-950/75 px-4 py-3.5">
        <div className="row-b">
          <div className="row gap-2.5 min-w-0">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 shrink-0">
              <Bot className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-bold text-white truncate">Personal Strategy Co-Pilot</h2>
              <p className="t11 text-slate-400 truncate">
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
              <Trash2 className="ico-sm" />
            </button>
          )}
        </div>

        <SegmentedControl
          options={[
            { id: 'chat' as const, label: <><MessageSquareText className="ico-sm text-emerald-400" /><span>Strategist Chat</span></> },
            { id: 'pulses' as const, label: <><CalendarClock className="ico-sm text-sky-400" /><span>Weekly Pulses{digests.length > 0 ? ` (${digests.length})` : ''}</span></> },
          ]}
          value={panelTab}
          onChange={setPanelTab}
          className="mt-3 grid grid-cols-2 box bg-slate-900 p-1 text-xs font-bold"
          buttonClassName="inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 transition"
          activeClassName="bg-slate-800 text-white shadow"
          inactiveClassName="text-slate-400 hover:text-slate-200"
        />
      </div>

      {panelTab === 'chat' ? (
        <>
          <div className="flex-1 min-h-[320px] overflow-y-auto px-4 py-4 space-y-3.5">
            {isLoadingChat ? (
              <div className="flex h-32 items-center justify-center text-xs text-slate-400 gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-emerald-400" />
                <span>Loading conversation...</span>
              </div>
            ) : messages.length === 0 ? (
              <div className="box-dashed bg-slate-950/60 p-4 space-y-3">
                <div className="row text-xs font-bold text-emerald-300">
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
                  <div className="mt-1 px-1 t10 font-mono text-slate-500">
                    {m.channel === 'line' ? 'LINE · ' : ''}
                    {formatTimeInTz(m.created_at, userTimezone)}
                  </div>
                </div>
              ))
            )}

            {isSending && (
              <div className="flex items-start">
                <div className="inline-flex items-center gap-2 rounded-2xl border border-slate-800 bg-slate-950/90 px-3.5 py-2.5 text-xs text-emerald-300">
                  <Loader2 className="ico-sm animate-spin" />
                  <span>Checking your status, Thai tax &amp; live market prices...</span>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <ChatComposer
            value={inputText}
            onChange={setInputText}
            images={attachedImages}
            onImagesChange={setAttachedImages}
            onSend={() => void handleSend()}
            isSending={isSending}
            placeholder={`Ask how to reach ${goalLabel}, compare swings, or paste a chart screenshot...`}
            formClassName="shrink-0 border-t border-slate-800/90 bg-slate-950/85 p-3 space-y-2.5"
            onImageWarning={(w) => onNotify('amber', w)}
            topSlot={
              <div className="flex flex-wrap gap-1.5">
                {strategyStarters.map((s) => (
                  <button
                    key={s.label}
                    type="button"
                    disabled={isSending}
                    onClick={() => handleSend(s.prompt)}
                    className="box-sm bg-slate-900 px-2.5 py-1 t11 font-semibold text-slate-300 hover:border-emerald-500/40 hover:text-emerald-300 disabled:opacity-45 transition"
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            }
          />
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
