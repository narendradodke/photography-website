import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Plus,
  Trash2,
  Star,
  Eye,
  EyeOff,
  CheckCircle,
  Search,
  MessageSquare,
} from 'lucide-react';
import {
  getAdminTestimonials,
  createTestimonial,
  approveTestimonial,
  hideTestimonial,
  deleteTestimonial,
} from '../services/adminApi';
import type { TestimonialAdminItem } from '../types';
import { DataTable, type Column } from '../components/DataTable';
import { FormModal } from '../components/FormModal';
import { ConfirmationDialog } from '../components/ConfirmationDialog';
import { ErrorState } from '../components/ErrorState';
import { useAdminAuthStore } from '../store/authStore';

const PAGE_SIZE = 10;

export const TestimonialsPage: React.FC = () => {
  const [reviews, setReviews] = useState<TestimonialAdminItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters & Search
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'PENDING' | 'APPROVED' | 'HIDDEN'>('ALL');
  const [brandFilter, setBrandFilter] = useState<'ALL' | 'MR PHOTOWALA' | 'KINNU CLICKS'>('ALL');
  const [ratingFilter, setRatingFilter] = useState<number>(0);
  const [searchQuery, setSearchQuery] = useState('');
  const [page, setPage] = useState(1);

  // Modals
  const [searchParams, setSearchParams] = useSearchParams();
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [viewTarget, setViewTarget] = useState<TestimonialAdminItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TestimonialAdminItem | null>(null);
  const [actionLoadingId, setActionLoadingId] = useState<string | null>(null);

  // Add Review Form Fields
  const [formName, setFormName] = useState('');
  const [formBrand, setFormBrand] = useState<'MR PHOTOWALA' | 'KINNU CLICKS'>('MR PHOTOWALA');
  const [formRating, setFormRating] = useState(5);
  const [formQuote, setFormQuote] = useState('');
  const [formApproved, setFormApproved] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const { addToast } = useAdminAuthStore();

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getAdminTestimonials();
      setReviews(data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to retrieve client reviews.');
    } finally {
      setLoading(false);
    }
  }, []);

  const openCreateModal = useCallback(() => {
    setFormName('');
    setFormBrand('MR PHOTOWALA');
    setFormRating(5);
    setFormQuote('');
    setFormApproved(true);
    setIsFormOpen(true);
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (searchParams.get('action') === 'add') {
      openCreateModal();
      searchParams.delete('action');
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams, openCreateModal]);

  const getEffectiveStatus = (r: TestimonialAdminItem): 'PENDING' | 'APPROVED' | 'HIDDEN' => {
    if (r.status === 'PENDING' || r.status === 'APPROVED' || r.status === 'HIDDEN') {
      return r.status;
    }
    return r.is_approved ? 'APPROVED' : 'HIDDEN';
  };

  // Real Dashboard Stats from DB records
  const stats = useMemo(() => {
    let pending = 0;
    let approved = 0;
    let hidden = 0;
    let approvedRatingSum = 0;

    for (const r of reviews) {
      const st = getEffectiveStatus(r);
      if (st === 'PENDING') pending++;
      else if (st === 'APPROVED') {
        approved++;
        approvedRatingSum += Number(r.rating) || 0;
      } else {
        hidden++;
      }
    }

    const avgApproved = approved > 0 ? (approvedRatingSum / approved).toFixed(1) : '0.0';
    return { total: reviews.length, pending, approved, hidden, avgApproved };
  }, [reviews]);

  const filteredReviews = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return reviews.filter((r) => {
      const st = getEffectiveStatus(r);
      const brand = (r.brand || r.event || 'MR PHOTOWALA').toUpperCase();
      const name = (r.customer_name || r.name || '').toLowerCase();
      const text = (r.review_text || r.quote || '').toLowerCase();

      if (statusFilter !== 'ALL' && st !== statusFilter) return false;
      if (brandFilter !== 'ALL' && brand !== brandFilter) return false;
      if (ratingFilter > 0 && Number(r.rating) !== ratingFilter) return false;
      if (q && !name.includes(q) && !text.includes(q)) return false;
      return true;
    });
  }, [reviews, statusFilter, brandFilter, ratingFilter, searchQuery]);

  const totalPages = Math.max(1, Math.ceil(filteredReviews.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paginatedReviews = filteredReviews.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const handleApprove = async (r: TestimonialAdminItem) => {
    setActionLoadingId(r.id);
    try {
      await approveTestimonial(r.id);
      addToast({
        type: 'success',
        title: 'Review Approved',
        message: `Review by "${r.customer_name || r.name}" is now visible on the public website.`,
      });
      if (viewTarget?.id === r.id) {
        setViewTarget({ ...r, status: 'APPROVED', is_approved: 1, is_visible: true });
      }
      await loadData();
    } catch {
      addToast({ type: 'error', title: 'Action Failed', message: 'Could not approve review.' });
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleHide = async (r: TestimonialAdminItem) => {
    setActionLoadingId(r.id);
    try {
      await hideTestimonial(r.id);
      addToast({
        type: 'info',
        title: 'Review Hidden',
        message: `Review by "${r.customer_name || r.name}" has been hidden from the public website.`,
      });
      if (viewTarget?.id === r.id) {
        setViewTarget({ ...r, status: 'HIDDEN', is_approved: 0, is_visible: false });
      }
      await loadData();
    } catch {
      addToast({ type: 'error', title: 'Action Failed', message: 'Could not hide review.' });
    } finally {
      setActionLoadingId(null);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setActionLoadingId(deleteTarget.id);
    try {
      await deleteTestimonial(deleteTarget.id);
      addToast({ type: 'success', title: 'Review Deleted', message: 'Customer review permanently deleted.' });
      if (viewTarget?.id === deleteTarget.id) setViewTarget(null);
      setDeleteTarget(null);
      await loadData();
    } catch {
      addToast({ type: 'error', title: 'Delete Failed', message: 'Could not delete review.' });
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      await createTestimonial({
        name: formName.trim(),
        event: formBrand,
        brand: formBrand,
        rating: formRating,
        quote: formQuote.trim(),
        avatar: '',
        is_approved: formApproved,
        status: formApproved ? 'APPROVED' : 'PENDING',
      });
      addToast({ type: 'success', title: 'Review Added', message: 'Client review saved.' });
      setIsFormOpen(false);
      await loadData();
    } catch (err: any) {
      addToast({
        type: 'error',
        title: 'Save Failed',
        message: err?.response?.data?.detail || 'Failed to save review.',
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const formatDate = (iso?: string) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
  };

  const renderStatusBadge = (st: 'PENDING' | 'APPROVED' | 'HIDDEN') => {
    if (st === 'APPROVED') {
      return (
        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
          Approved
        </span>
      );
    }
    if (st === 'PENDING') {
      return (
        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-amber-500/15 text-amber-300 border border-amber-500/30">
          Pending
        </span>
      );
    }
    return (
      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-neutral-700/40 text-neutral-400 border border-neutral-700">
        Hidden
      </span>
    );
  };

  const columns: Column<TestimonialAdminItem>[] = [
    {
      header: 'Customer Name',
      render: (r) => (
        <span className="font-medium text-white whitespace-nowrap">{r.customer_name || r.name}</span>
      ),
    },
    {
      header: 'Brand',
      render: (r) => (
        <span className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded bg-[#D4AF37]/10 text-[#D4AF37] border border-[#D4AF37]/30 whitespace-nowrap">
          {r.brand || r.event || 'MR PHOTOWALA'}
        </span>
      ),
    },
    {
      header: 'Rating',
      render: (r) => (
        <div className="flex items-center gap-0.5 text-[#D4AF37]" title={`${r.rating} / 5`}>
          {[1, 2, 3, 4, 5].map((s) => (
            <Star key={s} className={`w-3.5 h-3.5 ${s <= (r.rating || 0) ? 'fill-[#D4AF37]' : 'text-neutral-700'}`} />
          ))}
        </div>
      ),
    },
    {
      header: 'Review Preview',
      render: (r) => (
        <p className="max-w-xs truncate text-neutral-300" title={r.review_text || r.quote}>
          {r.review_text || r.quote}
        </p>
      ),
    },
    {
      header: 'Submission Date',
      render: (r) => <span className="text-neutral-400 whitespace-nowrap">{formatDate(r.created_at)}</span>,
    },
    {
      header: 'Status',
      render: (r) => renderStatusBadge(getEffectiveStatus(r)),
    },
    {
      header: 'Actions',
      render: (r) => {
        const st = getEffectiveStatus(r);
        const busy = actionLoadingId === r.id;
        return (
          <div className="flex items-center gap-1.5 whitespace-nowrap">
            <button
              type="button"
              onClick={() => setViewTarget(r)}
              className="px-2 py-1 rounded bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-[10px] uppercase tracking-wider font-medium inline-flex items-center gap-1"
              title="View full review"
            >
              <Eye className="w-3 h-3" />
              <span>View</span>
            </button>

            {st !== 'APPROVED' && (
              <button
                type="button"
                disabled={busy}
                onClick={() => handleApprove(r)}
                className="px-2 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 border border-emerald-500/30 text-[10px] uppercase tracking-wider font-medium inline-flex items-center gap-1 disabled:opacity-50"
                title="Approve and show on public website"
              >
                <CheckCircle className="w-3 h-3" />
                <span>Show</span>
              </button>
            )}

            {st !== 'HIDDEN' && (
              <button
                type="button"
                disabled={busy}
                onClick={() => handleHide(r)}
                className="px-2 py-1 rounded bg-amber-600/20 hover:bg-amber-600/35 text-amber-300 border border-amber-500/30 text-[10px] uppercase tracking-wider font-medium inline-flex items-center gap-1 disabled:opacity-50"
                title="Hide from public website"
              >
                <EyeOff className="w-3 h-3" />
                <span>Hide</span>
              </button>
            )}

            <button
              type="button"
              disabled={busy}
              onClick={() => setDeleteTarget(r)}
              className="p-1.5 rounded bg-red-600/15 hover:bg-red-600/30 text-red-400 border border-red-500/20 disabled:opacity-50"
              title="Delete review permanently"
              aria-label={`Delete review by ${r.customer_name || r.name}`}
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="space-y-6">
      {/* Top Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-serif text-lg font-bold text-white">Client Reviews &amp; Memoirs</h3>
          <p className="text-xs text-neutral-400 mt-0.5">
            Moderate, approve, hide, and manage genuine customer reviews for MR PHOTOWALA &amp; KINNU CLICKS.
          </p>
        </div>

        <button
          onClick={openCreateModal}
          className="px-4 py-2.5 rounded bg-[#D4AF37] hover:bg-[#E6C558] text-black text-xs font-semibold uppercase tracking-wider flex items-center gap-2 transition-colors shadow-lg shadow-[#D4AF37]/15"
        >
          <Plus className="w-4 h-4" />
          <span>Add Review</span>
        </button>
      </div>

      {/* Reviews Dashboard Summary Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        <div className="bg-[#141414] border border-neutral-800 rounded p-4">
          <span className="text-[10px] uppercase tracking-widest text-neutral-400 block">Total Reviews</span>
          <span className="font-serif text-2xl font-bold text-white mt-1 block">{stats.total}</span>
        </div>
        <div className="bg-[#141414] border border-amber-500/25 rounded p-4">
          <span className="text-[10px] uppercase tracking-widest text-amber-300 block">Pending</span>
          <span className="font-serif text-2xl font-bold text-amber-300 mt-1 block">{stats.pending}</span>
        </div>
        <div className="bg-[#141414] border border-emerald-500/25 rounded p-4">
          <span className="text-[10px] uppercase tracking-widest text-emerald-300 block">Approved</span>
          <span className="font-serif text-2xl font-bold text-emerald-300 mt-1 block">{stats.approved}</span>
        </div>
        <div className="bg-[#141414] border border-neutral-800 rounded p-4">
          <span className="text-[10px] uppercase tracking-widest text-neutral-400 block">Hidden</span>
          <span className="font-serif text-2xl font-bold text-neutral-300 mt-1 block">{stats.hidden}</span>
        </div>
        <div className="col-span-2 sm:col-span-1 bg-[#141414] border border-[#D4AF37]/30 rounded p-4">
          <span className="text-[10px] uppercase tracking-widest text-[#D4AF37] block">Avg Approved</span>
          <div className="flex items-center gap-1.5 mt-1">
            <Star className="w-4 h-4 text-[#D4AF37] fill-[#D4AF37]" />
            <span className="font-serif text-2xl font-bold text-white">{stats.avgApproved}</span>
          </div>
        </div>
      </div>

      {/* Filters & Search */}
      <div className="bg-[#141414] border border-neutral-800 rounded p-4 flex flex-col lg:flex-row gap-3 lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          {(['ALL', 'PENDING', 'APPROVED', 'HIDDEN'] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => {
                setStatusFilter(st);
                setPage(1);
              }}
              className={`px-3 py-1.5 rounded text-[11px] uppercase tracking-wider font-semibold transition-colors ${
                statusFilter === st
                  ? 'bg-[#D4AF37] text-black'
                  : 'bg-neutral-900 text-neutral-400 hover:text-white border border-neutral-800'
              }`}
            >
              {st === 'ALL' ? 'All Reviews' : st}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Filter by brand"
            value={brandFilter}
            onChange={(e) => {
              setBrandFilter(e.target.value as any);
              setPage(1);
            }}
            className="bg-[#181818] border border-neutral-700 text-xs text-white px-3 py-2 rounded focus:outline-none focus:border-[#D4AF37]"
          >
            <option value="ALL">All Brands</option>
            <option value="MR PHOTOWALA">MR PHOTOWALA</option>
            <option value="KINNU CLICKS">KINNU CLICKS</option>
          </select>

          <select
            aria-label="Filter by rating"
            value={ratingFilter}
            onChange={(e) => {
              setRatingFilter(Number(e.target.value));
              setPage(1);
            }}
            className="bg-[#181818] border border-neutral-700 text-xs text-white px-3 py-2 rounded focus:outline-none focus:border-[#D4AF37]"
          >
            <option value={0}>All Ratings</option>
            <option value={5}>5 Stars</option>
            <option value={4}>4 Stars</option>
            <option value={3}>3 Stars</option>
            <option value={2}>2 Stars</option>
            <option value={1}>1 Star</option>
          </select>

          <div className="relative flex-1 sm:flex-initial min-w-[190px]">
            <Search className="w-3.5 h-3.5 text-neutral-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setPage(1);
              }}
              placeholder="Search customer..."
              className="w-full bg-[#181818] border border-neutral-700 text-xs text-white pl-8 pr-3 py-2 rounded focus:outline-none focus:border-[#D4AF37]"
            />
          </div>
        </div>
      </div>

      {/* Reviews Table */}
      {error ? (
        <ErrorState message={error} onRetry={loadData} />
      ) : (
        <DataTable
          columns={columns}
          data={paginatedReviews}
          keyExtractor={(r) => r.id}
          isLoading={loading}
          emptyMessage="No customer reviews match your current filters."
          pagination={{
            currentPage: safePage,
            totalPages,
            totalItems: filteredReviews.length,
            pageSize: PAGE_SIZE,
            onPageChange: setPage,
          }}
        />
      )}

      {/* View Complete Review Modal */}
      <FormModal
        isOpen={!!viewTarget}
        onClose={() => setViewTarget(null)}
        title="Customer Review Details"
        subtitle={viewTarget ? `${viewTarget.brand || viewTarget.event || 'MR PHOTOWALA'} · ${formatDate(viewTarget.created_at)}` : ''}
        maxWidth="lg"
      >
        {viewTarget && (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-neutral-800">
              <div>
                <h4 className="font-serif text-xl text-white font-semibold">
                  {viewTarget.customer_name || viewTarget.name}
                </h4>
                <span className="text-[11px] uppercase tracking-widest text-[#D4AF37] font-semibold">
                  {viewTarget.brand || viewTarget.event || 'MR PHOTOWALA'}
                </span>
              </div>
              <div className="flex items-center gap-3">
                <div className="flex items-center gap-1 text-[#D4AF37]">
                  {[1, 2, 3, 4, 5].map((s) => (
                    <Star
                      key={s}
                      className={`w-4 h-4 ${s <= (viewTarget.rating || 0) ? 'fill-[#D4AF37]' : 'text-neutral-700'}`}
                    />
                  ))}
                </div>
                {renderStatusBadge(getEffectiveStatus(viewTarget))}
              </div>
            </div>

            <div className="bg-[#181818] border border-neutral-800 rounded p-4 text-sm text-neutral-200 leading-relaxed whitespace-pre-wrap break-words">
              <MessageSquare className="w-4 h-4 text-[#D4AF37] mb-2" />
              {viewTarget.review_text || viewTarget.quote}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 pt-3 border-t border-neutral-800">
              {getEffectiveStatus(viewTarget) !== 'APPROVED' && (
                <button
                  type="button"
                  onClick={() => handleApprove(viewTarget)}
                  className="px-4 py-2 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold uppercase tracking-wider inline-flex items-center gap-1.5"
                >
                  <CheckCircle className="w-3.5 h-3.5" />
                  <span>Approve &amp; Show</span>
                </button>
              )}
              {getEffectiveStatus(viewTarget) !== 'HIDDEN' && (
                <button
                  type="button"
                  onClick={() => handleHide(viewTarget)}
                  className="px-4 py-2 rounded bg-amber-600 hover:bg-amber-500 text-white text-xs font-semibold uppercase tracking-wider inline-flex items-center gap-1.5"
                >
                  <EyeOff className="w-3.5 h-3.5" />
                  <span>Hide Review</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setDeleteTarget(viewTarget)}
                className="px-4 py-2 rounded bg-red-600/20 hover:bg-red-600/35 text-red-300 border border-red-500/30 text-xs font-semibold uppercase tracking-wider inline-flex items-center gap-1.5"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete</span>
              </button>
            </div>
          </div>
        )}
      </FormModal>

      {/* Add Review Modal */}
      <FormModal
        isOpen={isFormOpen}
        onClose={() => setIsFormOpen(false)}
        title="Add Client Review"
        subtitle="Create a verified review entry for MR PHOTOWALA or KINNU CLICKS"
        maxWidth="lg"
      >
        <form onSubmit={handleCreateSubmit} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs uppercase tracking-widest text-neutral-400 font-semibold mb-1.5">
                Customer Name *
              </label>
              <input
                type="text"
                required
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="e.g. Ananya & Rohan"
                className="w-full bg-[#181818] border border-neutral-700 text-white text-sm px-3.5 py-2.5 rounded focus:outline-none focus:border-[#D4AF37]"
              />
            </div>

            <div>
              <label className="block text-xs uppercase tracking-widest text-neutral-400 font-semibold mb-1.5">
                Brand *
              </label>
              <select
                value={formBrand}
                onChange={(e) => setFormBrand(e.target.value as 'MR PHOTOWALA' | 'KINNU CLICKS')}
                className="w-full bg-[#181818] border border-neutral-700 text-white text-sm px-3.5 py-2.5 rounded focus:outline-none focus:border-[#D4AF37]"
              >
                <option value="MR PHOTOWALA">MR PHOTOWALA</option>
                <option value="KINNU CLICKS">KINNU CLICKS</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs uppercase tracking-widest text-neutral-400 font-semibold mb-1.5">
              Star Rating (1–5)
            </label>
            <div className="flex items-center gap-2 py-1">
              {[1, 2, 3, 4, 5].map((star) => (
                <button
                  key={star}
                  type="button"
                  onClick={() => setFormRating(star)}
                  className="p-1 hover:scale-110 transition-transform"
                  aria-label={`Set rating ${star}`}
                >
                  <Star className={`w-6 h-6 ${star <= formRating ? 'text-[#D4AF37] fill-[#D4AF37]' : 'text-neutral-600'}`} />
                </button>
              ))}
              <span className="text-xs text-neutral-400 ml-2 font-mono">{formRating} / 5 Stars</span>
            </div>
          </div>

          <div>
            <label className="block text-xs uppercase tracking-widest text-neutral-400 font-semibold mb-1.5">
              Review Text *
            </label>
            <textarea
              required
              rows={4}
              value={formQuote}
              onChange={(e) => setFormQuote(e.target.value)}
              placeholder="Write the customer review..."
              className="w-full bg-[#181818] border border-neutral-700 text-white text-sm px-3.5 py-2.5 rounded focus:outline-none focus:border-[#D4AF37] resize-none"
            />
          </div>

          <div className="flex items-center gap-2 pt-2">
            <input
              type="checkbox"
              id="test_is_approved"
              checked={formApproved}
              onChange={(e) => setFormApproved(e.target.checked)}
              className="accent-[#D4AF37]"
            />
            <label htmlFor="test_is_approved" className="text-xs text-neutral-300">
              Publish immediately on public website (Approved)
            </label>
          </div>

          <div className="flex justify-end gap-3 pt-4 border-t border-neutral-800">
            <button
              type="button"
              onClick={() => setIsFormOpen(false)}
              className="px-4 py-2 text-xs uppercase tracking-wider text-neutral-400 hover:text-white"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-5 py-2 rounded bg-[#D4AF37] hover:bg-[#E6C558] text-black text-xs font-semibold uppercase tracking-wider disabled:opacity-50"
            >
              {isSubmitting ? 'Saving...' : 'Save Review'}
            </button>
          </div>
        </form>
      </FormModal>

      {/* Delete Confirmation */}
      <ConfirmationDialog
        isOpen={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={confirmDelete}
        title="Delete Customer Review?"
        message={`Permanently delete the review by "${deleteTarget?.customer_name || deleteTarget?.name}"? This action cannot be undone.`}
        confirmLabel="Delete Permanently"
        isDangerous={true}
      />
    </div>
  );
};
