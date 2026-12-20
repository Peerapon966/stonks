export const MAX_CHAT_IMAGES = 3;
const MAX_RAW_FILE_BYTES = 12 * 1024 * 1024;
const MAX_IMAGE_EDGE_PX = 1280;
const JPEG_QUALITY = 0.82;

function readBlobAsDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        resolve(reader.result);
      } else {
        reject(new Error('Failed to read image data.'));
      }
    };
    reader.onerror = () => reject(new Error('Could not read selected image.'));
    reader.readAsDataURL(blob);
  });
}

function loadImageElement(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('Could not decode image file.'));
    img.src = src;
  });
}

/**
 * Resize and compress a user-selected or pasted image file to a lightweight JPEG data URI
 * (crisp enough for TradingView charts & broker statements while staying ~100–250KB).
 */
export async function compressImageFileToDataUri(file: File | Blob): Promise<string> {
  if (!file.type || !file.type.startsWith('image/')) {
    throw new Error('Only image files (PNG, JPG, WEBP, GIF) are supported.');
  }
  if (file.size > MAX_RAW_FILE_BYTES) {
    throw new Error('Image is too large (max 12 MB before compression).');
  }

  const rawDataUrl = await readBlobAsDataUrl(file);
  try {
    const img = await loadImageElement(rawDataUrl);
    const width = img.naturalWidth || img.width;
    const height = img.naturalHeight || img.height;
    if (!width || !height) return rawDataUrl;

    const scale = Math.min(1, MAX_IMAGE_EDGE_PX / Math.max(width, height));
    const targetW = Math.max(1, Math.round(width * scale));
    const targetH = Math.max(1, Math.round(height * scale));

    const canvas = document.createElement('canvas');
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext('2d');
    if (!ctx) return rawDataUrl;

    ctx.fillStyle = '#0f172a';
    ctx.fillRect(0, 0, targetW, targetH);
    ctx.drawImage(img, 0, 0, targetW, targetH);

    const compressed = canvas.toDataURL('image/jpeg', JPEG_QUALITY);
    return compressed.length < rawDataUrl.length ? compressed : rawDataUrl;
  } catch {
    return rawDataUrl;
  }
}

export async function appendCompressedImages(
  existing: string[],
  files: FileList | File[] | null | undefined
): Promise<{ images: string[]; warning: string | null }> {
  if (!files || files.length === 0) {
    return { images: existing, warning: null };
  }
  const remainingSlots = MAX_CHAT_IMAGES - existing.length;
  if (remainingSlots <= 0) {
    return {
      images: existing,
      warning: `You can attach up to ${MAX_CHAT_IMAGES} images per message.`,
    };
  }

  const fileList = Array.from(files).filter((f) => f.type.startsWith('image/'));
  if (fileList.length === 0) {
    return {
      images: existing,
      warning: 'Only image files (PNG, JPG, WEBP, GIF) can be attached.',
    };
  }

  const selected = fileList.slice(0, remainingSlots);
  const next = [...existing];
  let warning: string | null =
    fileList.length > remainingSlots
      ? `Only the first ${MAX_CHAT_IMAGES} images were kept.`
      : null;

  for (const file of selected) {
    try {
      const uri = await compressImageFileToDataUri(file);
      next.push(uri);
    } catch (err) {
      warning = err instanceof Error ? err.message : 'Could not process image.';
    }
  }
  return { images: next, warning };
}

export function extractClipboardImageFiles(
  clipboardData: DataTransfer | null | undefined
): File[] {
  if (!clipboardData) return [];
  const files: File[] = [];
  if (clipboardData.items) {
    for (let i = 0; i < clipboardData.items.length; i += 1) {
      const item = clipboardData.items[i];
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
  }
  if (files.length === 0 && clipboardData.files) {
    for (let i = 0; i < clipboardData.files.length; i += 1) {
      const f = clipboardData.files[i];
      if (f.type.startsWith('image/')) files.push(f);
    }
  }
  return files;
}
