export const MAX_CHAT_IMAGES = 3;
const MAX_RAW_FILE_BYTES = 12 * 1024 * 1024;
const MAX_FINAL_DATA_URI_CHARS = 2_900_000;
const MAX_IMAGE_EDGE_PX = 1280;
const JPEG_QUALITY = 0.82;

const ALLOWED_IMAGE_MIME = new Set([
  'image/png',
  'image/jpeg',
  'image/jpg',
  'image/webp',
  'image/gif',
]);

function isAllowedImageFile(file: { type?: string }): boolean {
  return Boolean(file.type && ALLOWED_IMAGE_MIME.has(file.type.toLowerCase()));
}

function readBlobAsDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () =>
      typeof reader.result === 'string'
        ? resolve(reader.result)
        : reject(new Error('Failed to read image data.'));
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
 * Resize and compress a user-selected or pasted raster image to a lightweight JPEG data URI.
 * Blocks SVG/non-raster types and uses ObjectURLs to avoid holding two base64 copies in RAM.
 */
export async function compressImageFileToDataUri(file: File | Blob): Promise<string> {
  if (!isAllowedImageFile(file)) {
    throw new Error('Only PNG, JPG, WEBP, or GIF image files are supported.');
  }
  if (file.size > MAX_RAW_FILE_BYTES) {
    throw new Error('Image is too large (max 12 MB before compression).');
  }

  const objUrl = URL.createObjectURL(file);
  try {
    const img = await loadImageElement(objUrl);
    const width = img.naturalWidth || img.width;
    const height = img.naturalHeight || img.height;
    if (!width || !height) {
      throw new Error('Could not read image dimensions.');
    }

    const scale = Math.min(1, MAX_IMAGE_EDGE_PX / Math.max(width, height));
    const targetW = Math.max(1, Math.round(width * scale));
    const targetH = Math.max(1, Math.round(height * scale));

    const canvas = document.createElement('canvas');
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas compression is unavailable in this browser.');

    ctx.fillStyle = '#0f172a';
    ctx.fillRect(0, 0, targetW, targetH);
    ctx.drawImage(img, 0, 0, targetW, targetH);

    const compressed = canvas.toDataURL('image/jpeg', JPEG_QUALITY);
    if (file.size < 250_000) {
      const rawDataUrl = await readBlobAsDataUrl(file);
      const best = compressed.length < rawDataUrl.length ? compressed : rawDataUrl;
      if (best.length <= MAX_FINAL_DATA_URI_CHARS) return best;
    }
    if (compressed.length > MAX_FINAL_DATA_URI_CHARS) {
      throw new Error('Compressed image still exceeds the 2 MB upload limit.');
    }
    return compressed;
  } finally {
    URL.revokeObjectURL(objUrl);
  }
}

export async function appendCompressedImages(
  existing: string[],
  files: FileList | File[] | null | undefined
): Promise<{ images: string[]; warning: string | null }> {
  if (!files || files.length === 0) return { images: existing, warning: null };
  const remainingSlots = MAX_CHAT_IMAGES - existing.length;
  if (remainingSlots <= 0) {
    return { images: existing, warning: `You can attach up to ${MAX_CHAT_IMAGES} images per message.` };
  }

  const fileList = Array.from(files).filter((f) => isAllowedImageFile(f));
  if (fileList.length === 0) {
    return { images: existing, warning: 'Only PNG, JPG, WEBP, or GIF images can be attached.' };
  }

  const selected = fileList.slice(0, remainingSlots);
  let warning: string | null =
    fileList.length > remainingSlots ? `Only the first ${MAX_CHAT_IMAGES} images were kept.` : null;

  const settled = await Promise.allSettled(selected.map((f) => compressImageFileToDataUri(f)));
  const next = [...existing];
  for (const r of settled) {
    if (r.status === 'fulfilled') {
      next.push(r.value);
    } else {
      warning = r.reason instanceof Error ? r.reason.message : 'Could not process image.';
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
      if (item.kind === 'file' && isAllowedImageFile(item)) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
  }
  if (files.length === 0 && clipboardData.files) {
    for (let i = 0; i < clipboardData.files.length; i += 1) {
      const f = clipboardData.files[i];
      if (isAllowedImageFile(f)) files.push(f);
    }
  }
  return files;
}
