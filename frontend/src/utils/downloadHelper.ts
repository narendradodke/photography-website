/**
 * LensFrame Media Download Helper
 * Facilitates high-resolution photo, reel video, and album spread downloads.
 * Prioritizes FastAPI secure download endpoints, with client-side blob download fallback.
 */

const RAW_API_URL = (typeof import.meta !== 'undefined' && (import.meta as any)?.env?.VITE_API_URL) || 'http://localhost:8000';
const API_BASE = RAW_API_URL.replace(/\/api\/?$/, '').replace(/\/+$/, '');

export function buildDownloadEndpoint(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE}${normalizedPath}`;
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
    const objectUrl = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(objectUrl);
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

  const backendOk = await triggerDirectDownload(backendUrl, filename);
  if (backendOk) {
    return { success: true, message: 'Photo downloaded successfully.' };
  }

  const staticOk = await triggerDirectDownload(item.image, filename);
  if (staticOk) {
    return { success: true, message: 'Photo downloaded successfully.' };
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

  const backendOk = await triggerDirectDownload(backendUrl, filename);
  if (backendOk) {
    return { success: true, message: 'Reel video downloaded successfully.' };
  }

  // Fallback to local static video file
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

  const backendOk = await triggerDirectDownload(backendUrl, filename);
  if (backendOk) {
    return { success: true, message: 'Album spread downloaded successfully.' };
  }

  const staticOk = await triggerDirectDownload(targetImg, filename);
  if (staticOk) {
    return { success: true, message: 'Album spread downloaded successfully.' };
  }
  return { success: false, message: 'Failed to download album spread.' };
}
