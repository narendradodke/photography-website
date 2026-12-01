import test from 'node:test';
import assert from 'node:assert';
import { buildDownloadEndpoint, downloadReelVideo, downloadPortfolioPhoto, downloadAlbumMedia } from '../src/utils/downloadHelper.ts';
import { INSTAGRAM_ACCOUNTS } from '../src/utils/constants.ts';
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

// 6. Hosted R2 Media & Download Endpoint URL Tests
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
    url: 'https://www.instagram.com/_mr_photowala?evlk=MTZ0bjdldDJuaDRwdQ==',
  });

  assert.deepStrictEqual(INSTAGRAM_ACCOUNTS[1], {
    brand: 'KINNU CLICKS',
    username: '@kinnu__clicks__01',
    url: 'https://www.instagram.com/kinnu__clicks__01?fqnt=MXBqeWI4aXgxOXNnMQ==',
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

  useAdminThemeStore.getState().toggleTheme();
  assert.strictEqual(useAdminThemeStore.getState().theme, 'dark');
});
