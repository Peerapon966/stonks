import React, { useEffect, useState } from 'react';
import { X, ZoomIn } from 'lucide-react';
import { MAX_CHAT_IMAGES } from '../utils/chatImages';

interface ChatAttachmentStripProps {
  images: string[];
  disabled?: boolean;
  onRemove: (index: number) => void;
}

export const ChatAttachmentStrip: React.FC<ChatAttachmentStripProps> = ({
  images,
  disabled = false,
  onRemove,
}) => {
  if (images.length === 0) return null;

  return (
    <div className="flex items-center gap-2 overflow-x-auto pb-1">
      {images.map((src, idx) => (
        <div
          key={`${idx}-${src.slice(-18)}`}
          className="relative h-14 w-14 shrink-0 overflow-hidden rounded-lg border border-slate-700 bg-slate-900"
        >
          <img
            src={src}
            alt={`Attachment ${idx + 1}`}
            className="h-full w-full object-cover"
          />
          {!disabled && (
            <button
              type="button"
              onClick={() => onRemove(idx)}
              aria-label={`Remove attachment ${idx + 1}`}
              title="Remove image"
              className="absolute right-0.5 top-0.5 flex h-5 w-5 items-center justify-center rounded-full bg-slate-950/90 text-slate-200 hover:bg-rose-500 hover:text-white transition"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>
      ))}
      <span className="shrink-0 text-[10px] font-mono text-slate-500 pl-1">
        {images.length}/{MAX_CHAT_IMAGES}
      </span>
    </div>
  );
};

interface ChatMessageImagesProps {
  images?: string[];
}

export const ChatMessageImages: React.FC<ChatMessageImagesProps> = ({ images }) => {
  const [previewSrc, setPreviewSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!previewSrc) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewSrc(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [previewSrc]);

  if (!images || images.length === 0) return null;

  return (
    <>
      <div className="mb-2 flex flex-wrap gap-2">
        {images.map((src, idx) => (
          <button
            key={`${idx}-${src.slice(-18)}`}
            type="button"
            onClick={() => setPreviewSrc(src)}
            className="group relative overflow-hidden rounded-lg border border-emerald-500/30 bg-slate-950 focus:outline-none focus:ring-2 focus:ring-emerald-400"
            title="Click to inspect full image"
          >
            <img
              src={src}
              alt={`Uploaded chart ${idx + 1}`}
              className="h-20 w-28 sm:h-24 sm:w-32 object-cover transition group-hover:opacity-90"
            />
            <span className="pointer-events-none absolute bottom-1 right-1 flex h-5 w-5 items-center justify-center rounded bg-slate-950/80 text-slate-200 opacity-0 group-hover:opacity-100 transition">
              <ZoomIn className="h-3 w-3" />
            </span>
          </button>
        ))}
      </div>

      {previewSrc && (
        <div
          onClick={() => setPreviewSrc(null)}
          role="dialog"
          aria-modal="true"
          aria-label="Image preview"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/90 p-4 backdrop-blur-sm"
        >
          <button
            type="button"
            onClick={() => setPreviewSrc(null)}
            aria-label="Close image preview"
            className="absolute right-4 top-4 flex h-10 w-10 items-center justify-center rounded-full border border-slate-700 bg-slate-900 text-slate-200 hover:bg-slate-800 hover:text-white transition"
          >
            <X className="h-5 w-5" />
          </button>
          <img
            src={previewSrc}
            alt="Full size chat attachment"
            onClick={(e) => e.stopPropagation()}
            className="max-h-[88vh] max-w-[94vw] rounded-xl border border-slate-700 shadow-2xl object-contain"
          />
        </div>
      )}
    </>
  );
};
