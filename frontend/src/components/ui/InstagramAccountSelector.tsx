import React, { useState, useEffect, useId } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { X, ArrowUpRight } from 'lucide-react';
import { InstagramIcon } from './SocialIcons';
import { INSTAGRAM_ACCOUNTS } from '../../utils/constants';

interface InstagramAccountSelectorProps {
  children: React.ReactNode;
  className?: string;
  ariaLabel?: string;
}

export const InstagramAccountSelector: React.FC<InstagramAccountSelectorProps> = ({
  children,
  className = '',
  ariaLabel = 'Choose Instagram account',
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const titleId = useId();

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen]);

  const modalContent = (
    <AnimatePresence>
      {isOpen && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
        >
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => setIsOpen(false)}
            className="fixed inset-0 bg-black/80 backdrop-blur-sm"
          />

          {/* Popup Card */}
          <motion.div
            initial={{ opacity: 0, scale: 0.94, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.94, y: 12 }}
            transition={{ duration: 0.22, ease: 'easeOut' }}
            className="relative z-10 w-full max-w-sm bg-[#121212] dark:bg-[#121212] light:bg-white border border-[#D4AF37]/40 rounded-xl shadow-2xl shadow-black/60 overflow-hidden"
          >
            <div className="h-[2px] w-full bg-gradient-to-r from-transparent via-[#D4AF37] to-transparent" />

            {/* Header */}
            <div className="flex items-center justify-between px-5 py-4 border-b border-neutral-800 dark:border-neutral-800 light:border-neutral-200">
              <div className="flex items-center gap-3 min-w-0">
                <div className="p-2 rounded-full bg-[#D4AF37]/10 border border-[#D4AF37]/40 text-[#D4AF37] shrink-0">
                  <InstagramIcon size={16} />
                </div>
                <div className="min-w-0">
                  <h3
                    id={titleId}
                    className="font-serif text-base font-semibold text-white dark:text-white light:text-neutral-900 truncate"
                  >
                    Follow on Instagram
                  </h3>
                  <p className="text-[10px] uppercase tracking-[0.18em] text-[#D4AF37]">
                    Select an Account
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={() => setIsOpen(false)}
                className="p-1.5 rounded-full text-neutral-400 hover:text-white dark:hover:text-white light:hover:text-neutral-900 hover:bg-white/10 transition-colors"
                aria-label="Close Instagram account selector"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Account Options */}
            <div className="p-4 space-y-3">
              {INSTAGRAM_ACCOUNTS.map((account) => (
                <a
                  key={account.username}
                  href={account.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => setIsOpen(false)}
                  className="group flex items-center justify-between gap-3 p-4 rounded-lg bg-[#1A1A1A] dark:bg-[#1A1A1A] light:bg-neutral-50 border border-neutral-800 dark:border-neutral-800 light:border-neutral-200 hover:border-[#D4AF37] hover:bg-[#D4AF37]/10 transition-all duration-200 focus:outline-none focus:ring-2 focus:ring-[#D4AF37]"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="p-2.5 rounded-full bg-black/50 dark:bg-black/50 light:bg-white border border-[#D4AF37]/30 text-[#D4AF37] group-hover:bg-[#D4AF37] group-hover:text-black transition-colors shrink-0">
                      <InstagramIcon size={16} />
                    </div>
                    <div className="min-w-0">
                      <span className="block font-serif text-sm font-semibold text-white dark:text-white light:text-neutral-900 group-hover:text-[#D4AF37] transition-colors truncate">
                        {account.brand}
                      </span>
                      <span className="block text-xs text-neutral-400 dark:text-neutral-400 light:text-neutral-600 font-mono truncate">
                        {account.username}
                      </span>
                    </div>
                  </div>

                  <ArrowUpRight className="w-4 h-4 text-neutral-500 group-hover:text-[#D4AF37] group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-all shrink-0" />
                </a>
              ))}
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );

  return (
    <>
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        className={className}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
      >
        {children}
      </button>

      {typeof document !== 'undefined' ? createPortal(modalContent, document.body) : modalContent}
    </>
  );
};
