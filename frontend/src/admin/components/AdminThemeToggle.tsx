import React from 'react';
import { Moon, Sun } from 'lucide-react';
import { useAdminThemeStore } from '../store/themeStore';

export const AdminThemeToggle: React.FC<{ className?: string }> = ({ className = '' }) => {
  const { theme, toggleTheme } = useAdminThemeStore();
  const isDark = theme === 'dark';

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={isDark ? 'Switch admin to Light Mode' : 'Switch admin to Dark Mode'}
      title={isDark ? 'Dark Mode (click for Light Mode)' : 'Light Mode (click for Dark Mode)'}
      className={`p-2 rounded-full border transition-all duration-200 flex items-center justify-center shrink-0 hover:scale-105 active:scale-95 ${
        isDark
          ? 'bg-neutral-900 border-neutral-800 text-[#D4AF37] hover:border-[#D4AF37]/50'
          : 'bg-white border-[#E2E8F0] text-[#C59B27] hover:border-[#D4AF37] shadow-sm'
      } ${className}`}
    >
      {isDark ? (
        <Moon className="w-4 h-4 text-[#D4AF37]" />
      ) : (
        <Sun className="w-4 h-4 text-[#C59B27]" />
      )}
    </button>
  );
};
