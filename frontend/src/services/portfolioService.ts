import { apiClient } from './api';
import portfolioData from '../data/portfolio.json';
import albumsData from '../data/albums.json';
import reelsData from '../data/reels.json';
import packagesData from '../data/packages.json';
import type {
  PortfolioItem,
  AlbumsData,
  ReelItem,
  PackageItem,
  TestimonialItem,
  PublicReviewsResponse,
  ReviewSubmissionPayload,
} from '../types/portfolio';

export async function getPortfolio(category?: string): Promise<PortfolioItem[]> {
  try {
    const url = category && category !== 'all' ? `/portfolio?category=${category}` : '/portfolio';
    const res = await apiClient.get<PortfolioItem[]>(url);
    return res.data;
  } catch {
    if (category && category !== 'all') {
      return (portfolioData as PortfolioItem[]).filter(item => item.category.toLowerCase() === category.toLowerCase());
    }
    return portfolioData as PortfolioItem[];
  }
}

export async function getAlbums(): Promise<AlbumsData> {
  try {
    const res = await apiClient.get<AlbumsData>('/albums');
    return res.data;
  } catch {
    return albumsData as AlbumsData;
  }
}

export async function getReels(): Promise<ReelItem[]> {
  try {
    const res = await apiClient.get<any[]>('/reels');
    return res.data.map((item) => ({
      id: item.id,
      shortcode: item.shortcode || '',
      url: item.url || '',
      embedUrl: item.embedUrl || item.embed_url || '',
      videoUrl: item.videoUrl || item.video_url || '',
      cover: item.cover || '',
      title: item.title,
      category: item.category,
      duration: item.duration || '0:45',
    }));
  } catch {
    return (reelsData as any[]).map((item) => ({
      id: item.id,
      shortcode: item.shortcode || '',
      url: item.url || '',
      embedUrl: item.embedUrl || item.embed_url || '',
      videoUrl: item.videoUrl || item.video_url || '',
      cover: item.cover || '',
      title: item.title,
      category: item.category,
      duration: item.duration || '0:45',
    }));
  }
}

export async function getPackages(): Promise<PackageItem[]> {
  try {
    const res = await apiClient.get<PackageItem[]>('/packages');
    return res.data;
  } catch {
    return packagesData as PackageItem[];
  }
}

export async function getTestimonials(): Promise<TestimonialItem[]> {
  try {
    const res = await apiClient.get<TestimonialItem[]>('/testimonials');
    return res.data;
  } catch {
    return [];
  }
}

export async function getApprovedReviews(): Promise<PublicReviewsResponse> {
  try {
    const res = await apiClient.get<PublicReviewsResponse>('/reviews');
    return res.data;
  } catch {
    return { reviews: [], total_count: 0, average_rating: 0 };
  }
}

export async function submitPublicReview(
  payload: ReviewSubmissionPayload
): Promise<{ success: boolean; id: string; status: string; message: string }> {
  const res = await apiClient.post('/reviews', payload);
  return res.data;
}
