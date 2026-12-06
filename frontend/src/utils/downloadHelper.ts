/**
 * LensFrame Media Download Helper
 * Facilitates high-resolution photo, reel video, and album spread downloads.
 * Prioritizes FastAPI secure download endpoints, with client-side blob download fallback.
 */

const DEFAULT_API_BASE_URL = 'http://localhost:8000/api';

/**
 * Normalize API base URL so it always ends with a single `/api` segment
 * without trailing slashes or duplicate `/api` paths.
 */
export function normalizeApiBaseUrl(rawUrl?: string): string {
  const candidate = (rawUrl ?? '').trim() || DEFAULT_API_BASE_URL;
  const stripped = candidate.replace(/\/+$/, '');
  if (!stripped) {
    return DEFAULT_API_BASE_URL;
  }
  return stripped.endsWith('/api') ? stripped : `${stripped}/api`;
}

const API_BASE = normalizeApiBaseUrl(
  typeof import.meta !== 'undefined' ? (import.meta as any)?.env?.VITE_API_URL : undefined
);

export function buildDownloadEndpoint(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const withoutApiPrefix = normalizedPath.replace(/^\/api(?=\/|$)/, '');
  return `${API_BASE}${withoutApiPrefix}`;
}

export interface DownloadResult {
  success: boolean;
  message?: string;
  isExternal?: boolean;
}

function sanitizeFilename(title: string, prefix: string, defaultExt: string): string {
  const slug = title
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '') || 'media';
  return `lensframe-${prefix}-${slug}${defaultExt}`;
}

function extractFilenameFromHeaders(response: Response, fallbackFilename: string): string {
  const disposition = response.headers?.get?.('Content-Disposition') || response.headers?.get?.('content-disposition');
  if (!disposition) {
    return fallbackFilename;
  }
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return fallbackFilename;
    }
  }
  const plainMatch = disposition.match(/filename="?([^";]+)"?/i);
  if (plainMatch?.[1]) {
    return plainMatch[1].trim() || fallbackFilename;
  }
  return fallbackFilename;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const objectUrl = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = objectUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.URL.revokeObjectURL(objectUrl);
}

type BackendDownloadOutcome =
  | { status: 'ok' }
  | { status: 'http_error'; httpStatus: number }
  | { status: 'network_error' }
  | { status: 'empty' };

async function attemptBackendDownload(backendUrl: string, fallbackFilename: string): Promise<BackendDownloadOutcome> {
  try {
    const response = await fetch(backendUrl);
    if (!response.ok) {
      return { status: 'http_error', httpStatus: response.status };
    }
    const blob = await response.blob();
    if (!blob || blob.size === 0) {
      return { status: 'empty' };
    }
    const resolvedFilename = extractFilenameFromHeaders(response, fallbackFilename);
    triggerBlobDownload(blob, resolvedFilename);
    return { status: 'ok' };
  } catch {
    return { status: 'network_error' };
  }
}

async function triggerDirectDownload(url: string, filename: string): Promise<boolean> {
  if (!url || !url.trim()) {
    return false;
  }

  try {
    const response = await fetch(url);
    if (!response.ok) {
      // Never report success on HTTP 404, 403, 500, etc.
      return false;
    }
    const blob = await response.blob();
    if (!blob || blob.size === 0) {
      return false;
    }
    triggerBlobDownload(blob, filename);
    return true;
  } catch {
    // If blob fetch fails due to CORS on a local relative path
    if (url.startsWith('/') && !url.startsWith('//')) {
      try {
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        return true;
      } catch {
        return false;
      }
    }
    return false;
  }
}

export async function downloadPortfolioPhoto(item: {
  id: string;
  title: string;
  image: string;
}): Promise<DownloadResult> {
  if (!item || !item.image) {
    return { success: false, message: 'Photo media not available.' };
  }

  const ext = item.image.endsWith('.webp') ? '.webp' : item.image.endsWith('.png') ? '.png' : '.jpg';
  const filename = sanitizeFilename(item.title, 'portfolio', ext);
  const backendUrl = buildDownloadEndpoint(`/api/download/portfolio/${item.id}`);

  const outcome = await attemptBackendDownload(backendUrl, filename);
  if (outcome.status === 'ok') {
    return { success: true, message: 'Photo downloaded successfully.' };
  }

  // Only fall back to static asset when backend is unreachable (network error)
  if (outcome.status === 'network_error') {
    const staticOk = await triggerDirectDownload(item.image, filename);
    if (staticOk) {
      return { success: true, message: 'Photo downloaded successfully.' };
    }
  }

  return { success: false, message: 'Failed to download high-resolution photo.' };
}

export async function downloadReelVideo(reel: {
  id: string;
  title: string;
  videoUrl?: string;
  video_url?: string;
  url?: string;
}): Promise<DownloadResult> {
  const rawVideo = reel.videoUrl || reel.video_url || '';
  const videoSrc = rawVideo.trim();

  // Check if this reel is external-only or an Instagram link (never treat hosted .mp4/.mov/.webm URLs as Instagram)
  const isExternalUrl = videoSrc.startsWith('http://') || videoSrc.startsWith('https://');
  const isHostedVideoFile = /\.(mp4|mov|webm)(\?.*)?$/i.test(videoSrc);
  const isInstagram = videoSrc.includes('instagram.com') || (!videoSrc && Boolean(reel.url));

  if (!videoSrc || isInstagram || (isExternalUrl && !isHostedVideoFile)) {
    const externalLink = reel.url || (isExternalUrl ? videoSrc : '');
    if (externalLink) {
      window.open(externalLink, '_blank', 'noopener,noreferrer');
      return {
        success: false,
        isExternal: true,
        message: 'This reel is hosted on Instagram. Opened external reel in new tab.',
      };
    }
    return {
      success: false,
      message: 'No video file available for this reel.',
    };
  }

  const extMatch = videoSrc.match(/\.(mp4|mov|webm)(?:\?.*)?$/i);
  const videoExt = extMatch ? `.${extMatch[1].toLowerCase()}` : '.mp4';
  const filename = sanitizeFilename(reel.title, 'reel', videoExt);
  const backendUrl = buildDownloadEndpoint(`/api/download/reel/${reel.id}`);

  const outcome = await attemptBackendDownload(backendUrl, filename);
  if (outcome.status === 'ok') {
    return { success: true, message: 'Reel video downloaded successfully.' };
  }
  if (outcome.status === 'http_error') {
    if (outcome.httpStatus === 404) {
      return { success: false, message: 'Video file is not available on server.' };
    }
    return { success: false, message: 'Failed to stream video file.' };
  }
  if (outcome.status === 'empty') {
    return { success: false, message: 'Failed to stream video file.' };
  }

  // Fallback to local static video file only when backend is unreachable
  const fallbackOk = await triggerDirectDownload(videoSrc, filename);
  if (fallbackOk) {
    return { success: true, message: 'Reel video downloaded successfully.' };
  }
  return { success: false, message: 'Video file could not be retrieved.' };
}

export async function downloadAlbumMedia(
  album: { id: string; title: string; cover: string },
  imageUrl?: string
): Promise<DownloadResult> {
  const targetImg = imageUrl || album.cover;
  if (!targetImg) {
    return { success: false, message: 'Album spread image not available.' };
  }

  const ext = targetImg.endsWith('.png') ? '.png' : targetImg.endsWith('.webp') ? '.webp' : '.jpg';
  const filename = sanitizeFilename(album.title, 'album-spread', ext);

  const query = imageUrl ? `?image_url=${encodeURIComponent(imageUrl)}` : '';
  const backendUrl = buildDownloadEndpoint(`/api/download/album/${album.id}${query}`);

  const outcome = await attemptBackendDownload(backendUrl, filename);
  if (outcome.status === 'ok') {
    return { success: true, message: 'Album spread downloaded successfully.' };
  }

  // Only fall back to static asset when backend is unreachable (network error)
  if (outcome.status === 'network_error') {
    const staticOk = await triggerDirectDownload(targetImg, filename);
    if (staticOk) {
      return { success: true, message: 'Album spread downloaded successfully.' };
    }
  }

  return { success: false, message: 'Failed to download album spread.' };
}
