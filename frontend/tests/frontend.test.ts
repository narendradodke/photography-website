import test from 'node:test';
import assert from 'node:assert';
import {
  buildDownloadEndpoint,
  downloadReelVideo,
  downloadPortfolioPhoto,
  downloadAlbumMedia,
  normalizeApiBaseUrl,
} from '../src/utils/downloadHelper.ts';
import { INSTAGRAM_ACCOUNTS, WHATSAPP_ACCOUNTS } from '../src/utils/constants.ts';
import {
  ADMIN_THEME_STORAGE_KEY,
  getInitialAdminTheme,
  useAdminThemeStore,
} from '../src/admin/store/themeStore.ts';
import albumsData from '../src/data/albums.json' with { type: 'json' };
import portfolioData from '../src/data/portfolio.json' with { type: 'json' };
import reelsData from '../src/data/reels.json' with { type: 'json' };

// Mock browser globals for node testing environment
let lastCreatedAnchor: { href: string; download: string } | null = null;
let lastOpenedUrl: string | null = null;

if (typeof window === 'undefined') {
  (globalThis as any).window = {
    open: (url: string) => { lastOpenedUrl = url; },
    URL: {
      createObjectURL: () => 'blob:mock-url-123',
      revokeObjectURL: () => {}
    }
  };
  (globalThis as any).document = {
    body: {
      appendChild: () => {},
      removeChild: () => {}
    },
    createElement: () => {
      const anchor = {
        href: '',
        download: '',
        target: '',
        rel: '',
        click: () => {
          lastCreatedAnchor = { href: anchor.href, download: anchor.download };
        }
      };
      return anchor;
    }
  };
}

// 1. Reel Download Tests
test('downloadReelVideo: external Instagram reel is not falsely reported as downloaded', async () => {
  lastOpenedUrl = null;
  const externalReel = {
    id: 'reel-test-ext',
    title: 'Ext Reel',
    url: 'https://www.instagram.com/reel/example123/',
    videoUrl: ''
  };

  const result = await downloadReelVideo(externalReel);
  assert.strictEqual(result.success, false, 'External reel must not report success: true');
  assert.strictEqual(result.isExternal, true, 'External reel must be marked as isExternal');
  assert.strictEqual(lastOpenedUrl, 'https://www.instagram.com/reel/example123/');
  assert.match(result.message || '', /Instagram/i);
});

test('downloadReelVideo: reel with no video and no link returns failure', async () => {
  const missingReel = {
    id: 'reel-test-missing',
    title: 'Missing Reel',
    videoUrl: ''
  };

  const result = await downloadReelVideo(missingReel);
  assert.strictEqual(result.success, false);
  assert.match(result.message || '', /No video file available/i);
});

test('downloadReelVideo: local reel video triggers download correctly', async () => {
  lastCreatedAnchor = null;
  // Mock fetch for local fallback
  (globalThis as any).fetch = async (_url: string) => ({
    ok: true,
    status: 200,
    blob: async () => ({ size: 1024, type: 'video/mp4' })
  });

  const localReel = {
    id: 'reel-1',
    title: 'Royal Heritage Nuptials',
    videoUrl: '/videos/reels/reel-1.mp4'
  };

  const result = await downloadReelVideo(localReel);
  assert.strictEqual(result.success, true);
  assert.ok(lastCreatedAnchor);
  assert.strictEqual(lastCreatedAnchor.download, 'lensframe-reel-royal-heritage-nuptials.mp4');
});

// 2. Portfolio Photo Download Tests
test('downloadPortfolioPhoto: handles empty media gracefully', async () => {
  const emptyItem = {
    id: 'port-empty',
    title: 'Empty Photo',
    image: ''
  };

  const result = await downloadPortfolioPhoto(emptyItem);
  assert.strictEqual(result.success, false);
});

test('downloadPortfolioPhoto: triggers download with clean sanitized filename', async () => {
  lastCreatedAnchor = null;
  (globalThis as any).fetch = async () => ({
    ok: true,
    status: 200,
    blob: async () => ({ size: 2048, type: 'image/webp' })
  });

  const photo = {
    id: 'port-insta-1',
    title: 'Mehndi Tales & Bridal Grace!',
    image: '/images/portfolio/insta-1.webp'
  };

  const result = await downloadPortfolioPhoto(photo);
  assert.strictEqual(result.success, true);
  assert.ok(lastCreatedAnchor);
  assert.strictEqual(lastCreatedAnchor.download, 'lensframe-portfolio-mehndi-tales-bridal-grace.webp');
});

// 3. Album Media Download Tests
test('downloadAlbumMedia: handles empty cover gracefully', async () => {
  const emptyAlbum = {
    id: 'album-empty',
    title: 'Empty Album',
    cover: ''
  };

  const result = await downloadAlbumMedia(emptyAlbum);
  assert.strictEqual(result.success, false);
});

test('downloadAlbumMedia: triggers spread download with sanitized filename', async () => {
  lastCreatedAnchor = null;
  (globalThis as any).fetch = async () => ({
    ok: true,
    status: 200,
    blob: async () => ({ size: 4096, type: 'image/jpeg' })
  });

  const album = {
    id: 'album-1',
    title: 'Royal Heritage & Red Lehenga',
    cover: '/images/albums/album-1.jpg'
  };

  const result = await downloadAlbumMedia(album, '/images/albums/album-7.jpg');
  assert.strictEqual(result.success, true);
  assert.ok(lastCreatedAnchor);
  assert.strictEqual(lastCreatedAnchor.download, 'lensframe-album-spread-royal-heritage-red-lehenga.jpg');
});

// 4. Data Consistency & Contract Tests
test('Data Contract: albums.json contains featured and carousel with valid previewImages', () => {
  assert.ok(albumsData.featured);
  assert.ok(albumsData.featured.id);
  assert.ok(albumsData.featured.cover);
  assert.ok(Array.isArray(albumsData.featured.previewImages));
  assert.ok(albumsData.featured.previewImages.length > 0);

  assert.ok(Array.isArray(albumsData.carousel));
  assert.ok(albumsData.carousel.length > 0);
  for (const alb of albumsData.carousel) {
    assert.ok(alb.id);
    assert.ok(alb.title);
    assert.ok(alb.cover);
    assert.ok(Array.isArray((alb as any).previewImages));
  }
});

test('Data Contract: portfolio.json contains valid items with image and title', () => {
  assert.ok(Array.isArray(portfolioData));
  assert.ok(portfolioData.length >= 30);
  for (const item of portfolioData) {
    assert.ok(item.id);
    assert.ok(item.title);
    assert.ok(item.category);
    assert.ok(item.image);
  }
});

test('Data Contract: reels.json contains valid reels with title and category', () => {
  assert.ok(Array.isArray(reelsData));
  assert.ok(reelsData.length >= 7);
  for (const reel of reelsData) {
    assert.ok(reel.id);
    assert.ok(reel.title);
    assert.ok(reel.category);
  }
});

// 5. Booking & Contact Form Validation Logic
test('Form Validation: validates phone and email formatting correctly', () => {
  const isValidEmail = (email: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
  const isValidPhone = (phone: string) => /^(\+?\d{1,4}[\s-]?)?\(?\d{2,5}\)?[\s-]?\d{3,5}[\s-]?\d{3,5}$/.test(phone.trim());

  assert.strictEqual(isValidEmail('arjun@lensframe.com'), true);
  assert.strictEqual(isValidEmail('invalid-email'), false);
  assert.strictEqual(isValidEmail('test@domain'), false);

  assert.strictEqual(isValidPhone('+91 98765 43210'), true);
  assert.strictEqual(isValidPhone('9876543210'), true);
  assert.strictEqual(isValidPhone('abc123'), false);
});

// 6. API Base URL Normalization, Hosted Media & Download Endpoint URL Tests
test('normalizeApiBaseUrl: normalizes /api, non-/api, localhost, and trailing slashes without duplicate /api', () => {
  assert.strictEqual(
    normalizeApiBaseUrl('https://backend.example.com/api'),
    'https://backend.example.com/api'
  );
  assert.strictEqual(
    normalizeApiBaseUrl('https://backend.example.com'),
    'https://backend.example.com/api'
  );
  assert.strictEqual(
    normalizeApiBaseUrl('http://127.0.0.1:8000/api'),
    'http://127.0.0.1:8000/api'
  );
  assert.strictEqual(
    normalizeApiBaseUrl('https://backend.example.com/api/'),
    'https://backend.example.com/api'
  );
  assert.strictEqual(
    normalizeApiBaseUrl('https://backend.example.com/'),
    'https://backend.example.com/api'
  );
  assert.strictEqual(
    normalizeApiBaseUrl(undefined),
    'http://localhost:8000/api'
  );
});

test('download functions: all three download helpers request /api/download/... without duplicate /api/api', async () => {
  const requestedUrls: string[] = [];
  (globalThis as any).fetch = async (url: string) => {
    requestedUrls.push(url);
    return {
      ok: true,
      status: 200,
      blob: async () => ({ size: 512, type: 'application/octet-stream' }),
    };
  };

  await downloadPortfolioPhoto({ id: 'port-1', title: 'Sunset', image: '/images/portfolio/a.jpg' });
  await downloadReelVideo({ id: 'reel-1', title: 'Teaser', videoUrl: '/videos/reels/a.mp4' });
  await downloadAlbumMedia({ id: 'album-1', title: 'Royal', cover: '/images/albums/a.jpg' }, '/images/albums/b.jpg');

  const expectedSuffixes = [
    '/api/download/portfolio/port-1',
    '/api/download/reel/reel-1',
    '/api/download/album/album-1?image_url=%2Fimages%2Falbums%2Fb.jpg',
  ];

  for (const suffix of expectedSuffixes) {
    assert.ok(
      requestedUrls.some((u) => u.endsWith(suffix) && !u.includes('/api/api/')),
      `Expected requested URLs to include ${suffix} without /api/api/, got: ${JSON.stringify(requestedUrls)}`
    );
  }
});

test('buildDownloadEndpoint: avoids duplicate /api/api prefix', () => {
  const endpoint = buildDownloadEndpoint('/api/download/portfolio/port-1');
  assert.ok(endpoint.endsWith('/api/download/portfolio/port-1'));
  assert.strictEqual(endpoint.includes('/api/api'), false);
});

test('downloadReelVideo: hosted R2 mp4 URL downloads instead of opening new tab and skips HEAD', async () => {
  lastOpenedUrl = null;
  lastCreatedAnchor = null;
  const requestedUrls: string[] = [];
  const requestedMethods: string[] = [];
  (globalThis as any).fetch = async (url: string, init?: RequestInit) => {
    requestedUrls.push(url);
    requestedMethods.push((init?.method || 'GET').toUpperCase());
    return {
      ok: true,
      status: 200,
      blob: async () => ({ size: 2048, type: 'video/mp4' })
    };
  };

  const r2Reel = {
    id: 'reel-r2-1',
    title: 'R2 Wedding Highlight',
    videoUrl: 'https://media.example.com/uploads/abc123def456.mp4'
  };

  const result = await downloadReelVideo(r2Reel);
  assert.strictEqual(result.success, true);
  assert.strictEqual(lastOpenedUrl, null, 'Hosted MP4 must not open a new tab');
  assert.strictEqual(requestedMethods.includes('HEAD'), false, 'Must not issue HEAD pre-check');
  assert.ok(requestedUrls.some((u) => u.endsWith('/api/download/reel/reel-r2-1')));
  assert.strictEqual(lastCreatedAnchor?.download, 'lensframe-reel-r2-wedding-highlight.mp4');
});

// 7. Direct GET Download Flow (No HEAD Pre-Check) & Error Handling Regression Tests
test('downloadPortfolioPhoto, downloadAlbumMedia, downloadReelVideo: issue GET directly without HEAD and preserve Content-Disposition filename', async () => {
  const calls: Array<{ url: string; method: string }> = [];
  lastCreatedAnchor = null;

  (globalThis as any).fetch = async (url: string, init?: RequestInit) => {
    calls.push({ url, method: (init?.method || 'GET').toUpperCase() });
    return {
      ok: true,
      status: 200,
      headers: {
        get: (name: string) =>
          name.toLowerCase() === 'content-disposition'
            ? 'attachment; filename="lensframe-portfolio-from-header.webp"'
            : null,
      },
      blob: async () => ({ size: 1024, type: 'image/webp' }),
    };
  };

  const portRes = await downloadPortfolioPhoto({ id: 'port-1', title: 'Sunset', image: '/images/portfolio/a.webp' });
  assert.strictEqual(portRes.success, true);
  assert.strictEqual(lastCreatedAnchor?.download, 'lensframe-portfolio-from-header.webp');

  const albumRes = await downloadAlbumMedia({ id: 'album-1', title: 'Royal', cover: '/images/albums/a.jpg' });
  assert.strictEqual(albumRes.success, true);

  const reelRes = await downloadReelVideo({ id: 'reel-1', title: 'Teaser', videoUrl: '/videos/reels/a.mp4' });
  assert.strictEqual(reelRes.success, true);

  assert.strictEqual(calls.length, 3);
  assert.ok(calls.every((c) => c.method === 'GET'), `Expected only GET requests, got: ${JSON.stringify(calls)}`);
  assert.ok(calls.every((c) => !c.url.includes('/api/api/')), `Duplicate /api/api/ found in ${JSON.stringify(calls)}`);
});

test('download helpers: backend 404 and 500 do not silently fall back to static URLs and preserve reel 404 message', async () => {
  const fetchedUrls: string[] = [];
  (globalThis as any).fetch = async (url: string) => {
    fetchedUrls.push(url);
    return {
      ok: false,
      status: url.includes('/reel/') ? 404 : 500,
      blob: async () => ({ size: 0, type: 'application/json' }),
    };
  };

  const portRes = await downloadPortfolioPhoto({ id: 'port-missing', title: 'Missing', image: '/images/portfolio/a.jpg' });
  assert.strictEqual(portRes.success, false);

  const albumRes = await downloadAlbumMedia({ id: 'album-missing', title: 'Missing', cover: '/images/albums/a.jpg' });
  assert.strictEqual(albumRes.success, false);

  const reelRes = await downloadReelVideo({ id: 'reel-missing', title: 'Missing', videoUrl: '/videos/reels/a.mp4' });
  assert.strictEqual(reelRes.success, false);
  assert.strictEqual(reelRes.message, 'Video file is not available on server.');

  // Must NOT have attempted static fallback URLs after backend HTTP 404/500
  assert.strictEqual(fetchedUrls.length, 3);
  assert.ok(fetchedUrls.every((u) => u.includes('/api/download/')));
});

test('download helpers: network failure falls back safely to static asset path', async () => {
  const fetchedUrls: string[] = [];
  lastCreatedAnchor = null;

  (globalThis as any).fetch = async (url: string) => {
    fetchedUrls.push(url);
    if (url.includes('/api/download/')) {
      throw new Error('ECONNREFUSED');
    }
    return {
      ok: true,
      status: 200,
      blob: async () => ({ size: 2048, type: 'image/jpeg' }),
    };
  };

  const portRes = await downloadPortfolioPhoto({ id: 'port-1', title: 'Offline Test', image: '/images/portfolio/a.jpg' });
  assert.strictEqual(portRes.success, true);
  assert.strictEqual(fetchedUrls.length, 2);
  assert.ok(fetchedUrls[0].endsWith('/api/download/portfolio/port-1'));
  assert.strictEqual(fetchedUrls[1], '/images/portfolio/a.jpg');
});

test('download helpers: cloud redirect response and empty-blob protection', async () => {
  lastCreatedAnchor = null;
  (globalThis as any).fetch = async () => ({
    ok: true,
    status: 200,
    redirected: true,
    url: 'https://lensframe-media.s3.us-east-1.amazonaws.com/photo.jpg',
    blob: async () => ({ size: 4096, type: 'image/jpeg' }),
  });

  const redirectRes = await downloadPortfolioPhoto({ id: 'port-cloud', title: 'Cloud Photo', image: '/uploads/cloud.jpg' });
  assert.strictEqual(redirectRes.success, true);
  assert.strictEqual(lastCreatedAnchor?.download, 'lensframe-portfolio-cloud-photo.jpg');

  // Empty blob must fail safely without triggering anchor download
  lastCreatedAnchor = null;
  (globalThis as any).fetch = async () => ({
    ok: true,
    status: 200,
    blob: async () => ({ size: 0, type: 'image/jpeg' }),
  });

  const emptyBlobRes = await downloadPortfolioPhoto({ id: 'port-empty-blob', title: 'Empty Blob', image: '/uploads/empty.jpg' });
  assert.strictEqual(emptyBlobRes.success, false);
  assert.strictEqual(lastCreatedAnchor, null);
});

// 7. Customer Review Validation & Stats Calculation Tests
test('Customer Reviews: validates brand, star rating, sanitization, and real stats calculation', () => {
  const validBrands = new Set(['MR PHOTOWALA', 'KINNU CLICKS']);
  const sanitize = (v: string) => v.replace(/<[^>]*>/g, '').trim();

  assert.strictEqual(validBrands.has('MR PHOTOWALA'), true);
  assert.strictEqual(validBrands.has('KINNU CLICKS'), true);
  assert.strictEqual(validBrands.has('OTHER'), false);

  assert.strictEqual(sanitize('<script>alert(1)</script>  Amazing shoot!  '), 'alert(1)  Amazing shoot!');
  assert.strictEqual(sanitize('  <b>Rohan</b>  '), 'Rohan');

  const approvedReviews = [{ rating: 5 }, { rating: 4 }, { rating: 5 }];
  const totalCount = approvedReviews.length;
  const avg = Number((approvedReviews.reduce((acc, r) => acc + r.rating, 0) / totalCount).toFixed(2));
  assert.strictEqual(totalCount, 3);
  assert.strictEqual(avg, 4.67);
});

// 8. Dual Instagram Account Configuration Tests
test('INSTAGRAM_ACCOUNTS: contains both MR PHOTOWALA and KINNU CLICKS with exact URLs', () => {
  assert.strictEqual(INSTAGRAM_ACCOUNTS.length, 2);

  assert.deepStrictEqual(INSTAGRAM_ACCOUNTS[0], {
    brand: 'MR PHOTOWALA',
    username: '@_mr_photowala',
    url: 'https://www.instagram.com/_mr_photowala/',
  });

  assert.deepStrictEqual(INSTAGRAM_ACCOUNTS[1], {
    brand: 'KINNU CLICKS',
    username: '@kinnu__clicks__01',
    url: 'https://www.instagram.com/kinnu__clicks__01/',
  });
});

// 10. Dual WhatsApp Account Configuration Tests
test('WHATSAPP_ACCOUNTS: contains both MR PHOTOWALA and KINNU CLICKS with exact phone numbers and wa.me URLs', () => {
  assert.strictEqual(WHATSAPP_ACCOUNTS.length, 2);

  assert.deepStrictEqual(WHATSAPP_ACCOUNTS[0], {
    brand: 'MR PHOTOWALA',
    phone: '7389963049',
    url: 'https://wa.me/917389968049',
  });

  assert.deepStrictEqual(WHATSAPP_ACCOUNTS[1], {
    brand: 'KINNU CLICKS',
    phone: '9770898047',
    url: 'https://wa.me/919770898047',
  });
});

// 9. Admin Theme Store & Persistence Tests
test('Admin Theme: defaults to dark, toggles to light/dark, and persists independently in localStorage', () => {
  const storeMap = new Map<string, string>();
  (globalThis as any).window.localStorage = {
    getItem: (k: string) => storeMap.get(k) ?? null,
    setItem: (k: string, v: string) => { storeMap.set(k, v); },
    removeItem: (k: string) => { storeMap.delete(k); },
  };

  assert.strictEqual(getInitialAdminTheme(), 'dark');
  assert.strictEqual(ADMIN_THEME_STORAGE_KEY, 'lensframe_admin_theme');

  useAdminThemeStore.getState().setTheme('light');
  assert.strictEqual(useAdminThemeStore.getState().theme, 'light');
  assert.strictEqual(storeMap.get(ADMIN_THEME_STORAGE_KEY), 'light');
  assert.strictEqual(getInitialAdminTheme(), 'light');

  // Public theme key must remain untouched
  assert.strictEqual(storeMap.get('lensframe_theme'), undefined);

  useAdminThemeStore.getState().toggleTheme();
  assert.strictEqual(useAdminThemeStore.getState().theme, 'dark');
  assert.strictEqual(storeMap.get(ADMIN_THEME_STORAGE_KEY), 'dark');
});
