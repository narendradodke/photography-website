import type { NavItem } from '../types/common';

export const SITE_NAME = 'LensFrame';
export const PHOTOGRAPHER_NAME = 'Arjun Sharma';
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
    url: 'https://www.instagram.com/_mr_photowala?evlk=MTZ0bjdldDJuaDRwdQ==',
  },
  {
    brand: 'KINNU CLICKS',
    username: '@kinnu__clicks__01',
    url: 'https://www.instagram.com/kinnu__clicks__01?fqnt=MXBqeWI4aXgxOXNnMQ==',
  },
];

export const SOCIAL_LINKS = {
  instagram: 'https://instagram.com',
  youtube: 'https://youtube.com',
  facebook: 'https://facebook.com',
  twitter: 'https://twitter.com',
};

export const CONTACT_INFO = {
  phone: '+91 98765 43210',
  hours: 'Mon - Sun, 9:00 AM - 8:00 PM',
  email: 'arjun@lensframe.com',
  responseNote: 'We reply within 24 hours',
  location: 'Indore, Madhya Pradesh',
  availability: 'Available Pan-India & Destinations Worldwide',
};
