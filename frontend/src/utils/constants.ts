import type { NavItem } from '../types/common';

export const SITE_NAME = 'MR PHOTOWALA & KINNU CLICKS';
export const PHOTOGRAPHER_NAME = 'MR PHOTOWALA & KINNU CLICKS';
export const TAGLINE = 'Capture · Create · Forever';

export const NAV_LINKS: NavItem[] = [
  { label: 'Home', href: '#home' },
  // { label: 'About', href: '#about' },
  { label: 'Portfolio', href: '#portfolio' },
  { label: 'Albums', href: '#albums' },
  { label: 'Reels', href: '#reels' },
  { label: 'Packages', href: '#packages' },
  { label: 'Booking', href: '#booking' },
  { label: 'Contact', href: '#contact' },
];

export interface InstagramAccount {
  brand: string;
  username: string;
  url: string;
}

export const INSTAGRAM_ACCOUNTS: InstagramAccount[] = [
  {
    brand: 'MR PHOTOWALA',
    username: '@_mr_photowala',
    url: 'https://www.instagram.com/_mr_photowala/',
  },
  {
    brand: 'KINNU CLICKS',
    username: '@kinnu__clicks__01',
    url: 'https://www.instagram.com/kinnu__clicks__01/',
  },
];

export interface WhatsAppAccount {
  brand: string;
  phone: string;
  url: string;
}

export const WHATSAPP_ACCOUNTS: WhatsAppAccount[] = [
  {
    brand: 'MR PHOTOWALA',
    phone: '7389963049',
    url: 'https://wa.me/917389968049',
  },
  {
    brand: 'KINNU CLICKS',
    phone: '9770898047',
    url: 'https://wa.me/919770898047',
  },
];

export const SOCIAL_LINKS = {
  instagram: 'https://instagram.com',
  youtube: 'https://youtube.com',
  facebook: 'https://facebook.com',
  twitter: 'https://twitter.com',
};

export interface BrandContact {
  brand: string;
  phone: string;
  email: string;
  instagramUrl: string;
}

export const BRAND_CONTACTS: BrandContact[] = [
  {
    brand: 'MR PHOTOWALA',
    phone: '7389963049',
    email: 'mrphotowala@gmail.com',
    instagramUrl: 'https://www.instagram.com/_mr_photowala/',
  },
  {
    brand: 'KINNU CLICKS',
    phone: '9770898047',
    email: 'kinnuclicks@gmail.com',
    instagramUrl: 'https://www.instagram.com/kinnu__clicks__01/',
  },
];

export const CONTACT_INFO = {
  phone: '7389963049',
  hours: 'Mon - Sun, 9:00 AM - 8:00 PM',
  email: 'mrphotowala@gmail.com',
  responseNote: 'We reply within 24 hours',
  location: 'Indore, Madhya Pradesh',
  availability: 'Available Pan-India & Destinations Worldwide',
};
