import React, { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import { Star, Quote, CheckCircle2, Send, MessageSquarePlus } from 'lucide-react';
import { SectionHeading } from '../ui/SectionHeading';
import { getApprovedReviews, submitPublicReview } from '../../services/portfolioService';
import type { TestimonialItem, ReviewBrand } from '../../types/portfolio';
import { fadeUp } from '../../utils/animations';

const REVIEW_BRANDS: ReviewBrand[] = ['MR PHOTOWALA', 'KINNU CLICKS'];

const sanitizePlainText = (value: string) => value.replace(/<[^>]*>/g, '').trim();

export const Testimonials: React.FC = () => {
  const [items, setItems] = useState<TestimonialItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [averageRating, setAverageRating] = useState(0);
  const [loading, setLoading] = useState(true);

  // Submission Form State
  const [customerName, setCustomerName] = useState('');
  const [selectedBrand, setSelectedBrand] = useState<ReviewBrand | ''>('');
  const [rating, setRating] = useState<number>(0);
  const [hoverRating, setHoverRating] = useState<number>(0);
  const [reviewText, setReviewText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    getApprovedReviews()
      .then((res) => {
        if (!mounted) return;
        setItems(res.reviews || []);
        setTotalCount(res.total_count || 0);
        setAverageRating(res.average_rating || 0);
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const handleStarKeyDown = (e: React.KeyboardEvent, starValue: number) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
      e.preventDefault();
      setRating(Math.min(5, starValue + 1));
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') {
      e.preventDefault();
      setRating(Math.max(1, starValue - 1));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    setValidationError(null);
    setSubmitSuccess(null);

    const cleanName = sanitizePlainText(customerName);
    const cleanReview = sanitizePlainText(reviewText);

    if (cleanName.length < 2) {
      setValidationError('Please enter your name (at least 2 characters).');
      return;
    }
    if (!selectedBrand) {
      setValidationError('Please select a brand (MR PHOTOWALA or KINNU CLICKS).');
      return;
    }
    if (rating < 1 || rating > 5) {
      setValidationError('Please select a star rating from 1 to 5.');
      return;
    }
    if (cleanReview.length < 10) {
      setValidationError('Please write at least 10 characters describing your experience.');
      return;
    }
    if (cleanReview.length > 1000) {
      setValidationError('Review cannot exceed 1000 characters.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await submitPublicReview({
        customer_name: cleanName,
        brand: selectedBrand,
        rating,
        review_text: cleanReview,
      });
      setSubmitSuccess(
        res.message ||
          'Thank you for sharing your experience! Your review has been submitted and is awaiting approval.'
      );
      setCustomerName('');
      setSelectedBrand('');
      setRating(0);
      setHoverRating(0);
      setReviewText('');
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setValidationError(
        typeof detail === 'string'
          ? detail
          : 'Unable to submit your review right now. Please try again shortly.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  const activeStars = hoverRating || rating;

  return (
    <section
      id="reviews"
      className="py-24 lg:py-32 bg-[#0E0E0E] dark:bg-[#0E0E0E] light:bg-[#FFFFFF] transition-colors duration-300"
    >
      <div className="max-w-7xl mx-auto px-6 lg:px-12">
        <SectionHeading
          tag="Kind Words"
          title="Client Reviews & Experiences"
          highlightWord="Reviews"
          subtitle="Genuine stories and ratings shared by couples and families who celebrated with MR PHOTOWALA & KINNU CLICKS."
        />

        {/* Real Calculated Summary Stats (shown only when approved reviews exist) */}
        {totalCount > 0 && (
          <div className="flex flex-wrap items-center justify-center gap-6 mb-12 py-4 px-6 bg-[#141414] dark:bg-[#141414] light:bg-[#F8F8F8] border border-neutral-800 dark:border-neutral-800 light:border-neutral-300 max-w-xl mx-auto">
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-1 text-[#D4AF37]">
                {[1, 2, 3, 4, 5].map((s) => (
                  <Star
                    key={s}
                    className={`w-4 h-4 ${
                      s <= Math.round(averageRating) ? 'fill-[#D4AF37]' : 'text-neutral-600'
                    }`}
                  />
                ))}
              </div>
              <span className="font-serif text-xl text-white dark:text-white light:text-neutral-900 font-semibold">
                {averageRating.toFixed(1)}
              </span>
              <span className="text-xs text-neutral-400">/ 5.0</span>
            </div>
            <div className="h-4 w-px bg-neutral-700 hidden sm:block" />
            <div className="text-xs uppercase tracking-[0.18em] text-neutral-300 dark:text-neutral-300 light:text-neutral-700">
              Based on <span className="text-[#D4AF37] font-semibold">{totalCount}</span> Verified{' '}
              {totalCount === 1 ? 'Review' : 'Reviews'}
            </div>
          </div>
        )}

        {/* Approved Public Reviews Grid or Empty State */}
        {loading ? (
          <div className="flex justify-center py-12">
            <div className="w-8 h-8 border-2 border-[#D4AF37] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : items.length === 0 ? (
          <div className="max-w-2xl mx-auto mb-16 p-8 text-center bg-[#141414] dark:bg-[#141414] light:bg-[#F8F8F8] border border-neutral-800 dark:border-neutral-800 light:border-neutral-300">
            <MessageSquarePlus className="w-8 h-8 text-[#D4AF37] mx-auto mb-3" />
            <h3 className="font-serif text-xl text-white dark:text-white light:text-neutral-900 mb-2">
              Be the First to Share Your Experience
            </h3>
            <p className="text-xs text-neutral-400 dark:text-neutral-400 light:text-neutral-600 leading-relaxed">
              No published client reviews yet. Have you worked with MR PHOTOWALA or KINNU CLICKS? Share your story below.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8 mb-16">
            {items.map((item) => {
              const displayName = item.customer_name || item.name;
              const displayBrand = item.brand || item.event || 'MR PHOTOWALA';
              const displayText = item.review_text || item.quote;
              const safeRating = Math.min(5, Math.max(1, Number(item.rating) || 5));

              return (
                <motion.div
                  key={item.id}
                  variants={fadeUp}
                  initial="hidden"
                  whileInView="visible"
                  viewport={{ once: true }}
                  className="relative p-6 sm:p-8 bg-[#141414] dark:bg-[#141414] light:bg-[#F8F8F8] border border-neutral-800 dark:border-neutral-800 light:border-neutral-300 flex flex-col justify-between"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-4">
                      <div className="flex items-center gap-1 text-[#D4AF37]" aria-label={`${safeRating} out of 5 stars`}>
                        {[1, 2, 3, 4, 5].map((s) => (
                          <Star
                            key={s}
                            className={`w-4 h-4 ${s <= safeRating ? 'fill-[#D4AF37]' : 'text-neutral-700'}`}
                          />
                        ))}
                      </div>
                      <span className="text-[10px] uppercase tracking-[0.16em] px-2.5 py-0.5 rounded bg-[#D4AF37]/10 text-[#D4AF37] border border-[#D4AF37]/30 font-semibold">
                        {displayBrand}
                      </span>
                    </div>

                    <Quote className="w-7 h-7 text-[#D4AF37]/30 mb-2" />

                    <p className="text-sm text-neutral-300 dark:text-neutral-300 light:text-neutral-700 italic leading-relaxed mb-6 font-light break-words">
                      "{displayText}"
                    </p>
                  </div>

                  <div className="pt-4 border-t border-neutral-800 dark:border-neutral-800 light:border-neutral-200 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <h4 className="font-serif text-sm font-medium text-white dark:text-white light:text-neutral-900 truncate">
                        {displayName}
                      </h4>
                      <p className="text-[11px] text-[#D4AF37] truncate">{displayBrand}</p>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </div>
        )}

        {/* Public Customer Review Submission Form */}
        <motion.div
          variants={fadeUp}
          initial="hidden"
          whileInView="visible"
          viewport={{ once: true }}
          className="max-w-3xl mx-auto bg-[#141414] dark:bg-[#141414] light:bg-[#F8F8F8] border border-neutral-800 dark:border-neutral-800 light:border-neutral-300 p-6 sm:p-10 shadow-xl"
        >
          <div className="text-center mb-8">
            <span className="text-[11px] uppercase tracking-[0.25em] text-[#D4AF37] font-semibold">
              Share Your Story
            </span>
            <h3 className="font-serif text-2xl sm:text-3xl text-white dark:text-white light:text-neutral-900 mt-1">
              Leave a Review
            </h3>
            <p className="text-xs text-neutral-400 dark:text-neutral-400 light:text-neutral-600 mt-1.5">
              Your feedback helps couples and families choose the right team for their special moments.
            </p>
          </div>

          {submitSuccess ? (
            <div className="py-8 text-center space-y-4">
              <div className="w-14 h-14 rounded-full bg-[#D4AF37]/15 text-[#D4AF37] flex items-center justify-center mx-auto border border-[#D4AF37]/40">
                <CheckCircle2 className="w-7 h-7" />
              </div>
              <p className="text-sm text-neutral-200 dark:text-neutral-200 light:text-neutral-800 max-w-md mx-auto leading-relaxed">
                {submitSuccess}
              </p>
              <button
                type="button"
                onClick={() => setSubmitSuccess(null)}
                className="px-6 py-2.5 rounded-full bg-[#D4AF37] hover:bg-[#E6C558] text-black text-xs font-semibold uppercase tracking-wider transition-colors"
              >
                Write Another Review
              </button>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-6" noValidate>
              {validationError && (
                <div
                  role="alert"
                  className="p-3 bg-red-950/40 border border-red-500/50 text-red-200 text-xs rounded"
                >
                  {validationError}
                </div>
              )}

              {/* Brand Selection */}
              <div>
                <label className="block text-xs uppercase tracking-widest text-neutral-400 dark:text-neutral-400 light:text-neutral-600 font-semibold mb-2.5">
                  Select Brand *
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3" role="radiogroup" aria-label="Brand Selection">
                  {REVIEW_BRANDS.map((brand) => {
                    const isSelected = selectedBrand === brand;
                    return (
                      <button
                        key={brand}
                        type="button"
                        role="radio"
                        aria-checked={isSelected}
                        onClick={() => setSelectedBrand(brand)}
                        className={`py-3 px-4 border text-xs font-semibold uppercase tracking-[0.18em] transition-all text-center ${
                          isSelected
                            ? 'bg-[#D4AF37] text-black border-[#D4AF37] shadow-md shadow-[#D4AF37]/20'
                            : 'bg-[#1C1C1C] dark:bg-[#1C1C1C] light:bg-white text-neutral-300 dark:text-neutral-300 light:text-neutral-700 border-neutral-700 dark:border-neutral-700 light:border-neutral-300 hover:border-[#D4AF37]/60'
                        }`}
                      >
                        {brand}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Customer Name & Star Rating */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                <div>
                  <label
                    htmlFor="review-customer-name"
                    className="block text-xs uppercase tracking-widest text-neutral-400 dark:text-neutral-400 light:text-neutral-600 font-semibold mb-2"
                  >
                    Your Name *
                  </label>
                  <input
                    id="review-customer-name"
                    type="text"
                    required
                    maxLength={100}
                    value={customerName}
                    onChange={(e) => setCustomerName(e.target.value)}
                    placeholder="e.g. Rohan & Priya"
                    className="w-full bg-[#1C1C1C] dark:bg-[#1C1C1C] light:bg-white border border-neutral-700 dark:border-neutral-700 light:border-neutral-300 text-white dark:text-white light:text-neutral-900 px-4 py-3 text-sm focus:outline-none focus:border-[#D4AF37] rounded-none"
                  />
                </div>

                <div>
                  <label className="block text-xs uppercase tracking-widest text-neutral-400 dark:text-neutral-400 light:text-neutral-600 font-semibold mb-2">
                    Your Rating *
                  </label>
                  <div className="flex items-center justify-between bg-[#1C1C1C] dark:bg-[#1C1C1C] light:bg-white border border-neutral-700 dark:border-neutral-700 light:border-neutral-300 px-4 py-2.5">
                    <div className="flex items-center gap-1.5" role="group" aria-label="Star Rating">
                      {[1, 2, 3, 4, 5].map((star) => {
                        const isFilled = star <= activeStars;
                        return (
                          <button
                            key={star}
                            type="button"
                            onClick={() => setRating(star)}
                            onMouseEnter={() => setHoverRating(star)}
                            onMouseLeave={() => setHoverRating(0)}
                            onKeyDown={(e) => handleStarKeyDown(e, star)}
                            aria-label={`Rate ${star} ${star === 1 ? 'star' : 'stars'}`}
                            aria-pressed={rating === star}
                            className="p-1 focus:outline-none focus:ring-1 focus:ring-[#D4AF37] rounded transition-transform hover:scale-110"
                          >
                            <Star
                              className={`w-5 h-5 transition-colors ${
                                isFilled
                                  ? 'text-[#D4AF37] fill-[#D4AF37]'
                                  : 'text-neutral-600 hover:text-[#D4AF37]/60'
                              }`}
                            />
                          </button>
                        );
                      })}
                    </div>
                    <span className="text-xs font-mono text-[#D4AF37]">
                      {rating > 0 ? `${rating} / 5` : 'Select'}
                    </span>
                  </div>
                </div>
              </div>

              {/* Written Review */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label
                    htmlFor="review-experience-text"
                    className="block text-xs uppercase tracking-widest text-neutral-400 dark:text-neutral-400 light:text-neutral-600 font-semibold"
                  >
                    Your Experience *
                  </label>
                  <span className="text-[10px] font-mono text-neutral-500">
                    {reviewText.trim().length} / 1000
                  </span>
                </div>
                <textarea
                  id="review-experience-text"
                  required
                  rows={4}
                  maxLength={1000}
                  value={reviewText}
                  onChange={(e) => setReviewText(e.target.value)}
                  placeholder="Share how our photography or cinematography team captured your celebration..."
                  className="w-full bg-[#1C1C1C] dark:bg-[#1C1C1C] light:bg-white border border-neutral-700 dark:border-neutral-700 light:border-neutral-300 text-white dark:text-white light:text-neutral-900 px-4 py-3 text-sm focus:outline-none focus:border-[#D4AF37] rounded-none resize-none"
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full py-4 rounded-full bg-[#D4AF37] hover:bg-[#E6C558] text-black font-semibold text-xs uppercase tracking-[0.2em] transition-all flex items-center justify-center gap-2 disabled:opacity-50"
              >
                {submitting ? (
                  <span>Submitting Review...</span>
                ) : (
                  <>
                    <span>Submit Your Review</span>
                    <Send className="w-3.5 h-3.5" />
                  </>
                )}
              </button>
            </form>
          )}
        </motion.div>
      </div>
    </section>
  );
};
