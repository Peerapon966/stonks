import React, { useRef } from 'react';
import { ImagePlus, Loader2, Send, Square } from './icons';
import {
  appendCompressedImages,
  extractClipboardImageFiles,
  MAX_CHAT_IMAGES,
} from '../utils/chatImages';
import { ChatAttachmentStrip } from './ChatImageTray';

interface ChatComposerProps {
  value: string;
  onChange: (value: string) => void;
  images: string[];
  onImagesChange: React.Dispatch<React.SetStateAction<string[]>>;
  onSend: () => void;
  onCancel?: () => void;
  isSending: boolean;
  disabled?: boolean;
  placeholder: string;
  sendTitle?: string;
  textareaClassName?: string;
  formClassName?: string;
  boxClassName?: string;
  topSlot?: React.ReactNode;
  onImageWarning?: (warning: string) => void;
}

export const ChatComposer: React.FC<ChatComposerProps> = ({
  value,
  onChange,
  images,
  onImagesChange,
  onSend,
  onCancel,
  isSending,
  disabled = false,
  placeholder,
  sendTitle = 'Send message',
  textareaClassName = 'text-xs sm:text-[13px]',
  formClassName = '',
  boxClassName = 'rounded-xl border border-slate-700 bg-slate-900 focus-within:border-emerald-500 transition overflow-hidden',
  topSlot,
  onImageWarning,
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const inputDisabled = disabled || isSending;

  const handleAttachFiles = async (files: FileList | File[] | null | undefined) => {
    if (!files || files.length === 0 || inputDisabled) return;
    const { images: nextImages, warning } = await appendCompressedImages(images, files);
    onImagesChange(nextImages);
    if (warning) onImageWarning?.(warning);
  };

  const handlePaste = async (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pastedImages = extractClipboardImageFiles(e.clipboardData);
    if (pastedImages.length === 0) return;
    e.preventDefault();
    await handleAttachFiles(pastedImages);
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSend();
      }}
      className={formClassName}
    >
      {topSlot}
      <ChatAttachmentStrip
        images={images}
        disabled={inputDisabled}
        onRemove={(idx) => onImagesChange((prev) => prev.filter((_, i) => i !== idx))}
      />
      <div className={boxClassName}>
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
          disabled={inputDisabled}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onPaste={(e) => void handlePaste(e)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              onSend();
            }
          }}
          placeholder={placeholder}
          className={`block w-full resize-none bg-transparent px-3 pt-2.5 pb-1.5 text-white placeholder-slate-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${textareaClassName}`}
        />
        <div className="row-b border-t border-slate-800/80 px-2.5 py-1.5">
          <button
            type="button"
            disabled={inputDisabled || images.length >= MAX_CHAT_IMAGES}
            onClick={() => fileInputRef.current?.click()}
            title="Attach chart screenshot or image (or paste with Ctrl+V)"
            className="iflex rounded-lg px-2.5 py-1.5 t11 font-semibold text-slate-300 hover:bg-slate-800 hover:text-emerald-300 disabled:opacity-35 disabled:cursor-not-allowed transition"
          >
            <ImagePlus className="ico-sm shrink-0" />
            <span>{images.length > 0 ? `Image (${images.length}/${MAX_CHAT_IMAGES})` : 'Image'}</span>
          </button>
          {isSending && onCancel ? (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-rose-500 px-3.5 text-xs font-bold text-white hover:bg-rose-400 transition"
              title="Cancel"
              aria-label="Cancel"
            >
              <Square className="h-3 w-3 fill-current" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={disabled || isSending || (!value.trim() && images.length === 0)}
              aria-label="Send message"
              title={sendTitle}
              className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-40 disabled:cursor-not-allowed transition"
            >
              {isSending ? (
                <Loader2 className="ico-sm animate-spin" />
              ) : (
                <>
                  <span>Send</span>
                  <Send className="ico-sm" />
                </>
              )}
            </button>
          )}
        </div>
      </div>
    </form>
  );
};
