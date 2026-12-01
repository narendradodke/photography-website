import { create } from 'zustand';

export type AdminTheme = 'dark' | 'light';

export const ADMIN_THEME_STORAGE_KEY = 'lensframe_admin_theme';

export function getInitialAdminTheme(): AdminTheme {
  if (typeof window !== 'undefined') {
    try {
      const saved = window.localStorage.getItem(ADMIN_THEME_STORAGE_KEY);
      if (saved === 'light' || saved === 'dark') {
        return saved;
      }
    } catch {
      // Ignore storage access errors
    }
  }
  return 'dark';
}

function applyAdminThemeAttribute(theme: AdminTheme) {
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.dataset.adminTheme = theme;
  }
}

interface AdminThemeState {
  theme: AdminTheme;
  setTheme: (theme: AdminTheme) => void;
  toggleTheme: () => void;
}

export const useAdminThemeStore = create<AdminThemeState>((set, get) => {
  const initial = getInitialAdminTheme();
  applyAdminThemeAttribute(initial);

  return {
    theme: initial,
    setTheme: (theme) => {
      try {
        window.localStorage.setItem(ADMIN_THEME_STORAGE_KEY, theme);
      } catch {
        // Ignore storage write errors
      }
      applyAdminThemeAttribute(theme);
      set({ theme });
    },
    toggleTheme: () => {
      const next: AdminTheme = get().theme === 'dark' ? 'light' : 'dark';
      get().setTheme(next);
    },
  };
});
