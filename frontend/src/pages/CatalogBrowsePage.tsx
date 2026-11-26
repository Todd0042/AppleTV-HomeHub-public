import {
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Film,
  Heart,
  RefreshCw,
  Search,
  Sparkles,
  Tv,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, getOrCreateClientDeviceKey } from "../api/client";
import { DateNightPanel } from "../components/DateNightPanel";
import { MediaCard } from "../components/MediaCard";
import { SelectDropdown, type SelectOption } from "../components/ui/SelectDropdown";
import type { CatalogFacets, MediaItem, ProviderSummary, SyncStatus } from "../types";

const PAGE_SIZE = 50;

const EMPTY_FACETS: CatalogFacets = {
  providers: [],
  genres: [],
  content_ratings: [],
  rating_ranges: [],
  rating_reasons: [],
  min_ratings: [],
};

function ensureSelectedOption(
  options: SelectOption[],
  selectedValue: string,
  fallbackLabel: string
): SelectOption[] {
  if (!selectedValue || options.some((o) => o.value === selectedValue)) {
    return options;
  }
  return [...options, { value: selectedValue, label: fallbackLabel, badge: "0" }];
}

const LARGE_LIST_JUMP_THRESHOLD = 20;

type PaginationToken = number | "ellipsis-left" | "ellipsis-right";

function siblingRadiusForWidth(widthPx: number): number {
  if (widthPx >= 1120) return 5;
  if (widthPx >= 920) return 4;
  if (widthPx >= 640) return 3;
  if (widthPx >= 460) return 2;
  return 1;
}

function buildPaginationTokens(
  currentPage: number,
  totalPages: number,
  siblingRadius: number
): PaginationToken[] {
  if (totalPages <= 1) return [1];

  const visible = new Set<number>([1, totalPages]);
  const windowStart = Math.max(1, currentPage - siblingRadius);
  const windowEnd = Math.min(totalPages, currentPage + siblingRadius);
  for (let p = windowStart; p <= windowEnd; p += 1) {
    visible.add(p);
  }

  const sorted = Array.from(visible).sort((a, b) => a - b);
  const tokens: PaginationToken[] = [];
  for (let i = 0; i < sorted.length; i += 1) {
    const p = sorted[i];
    if (i > 0) {
      const prev = sorted[i - 1];
      if (p - prev === 2) {
        tokens.push(prev + 1);
      } else if (p - prev > 2) {
        tokens.push(prev === 1 ? "ellipsis-left" : "ellipsis-right");
      }
    }
    tokens.push(p);
  }
  return tokens;
}

interface PaginationBarProps {
  testId: string;
  page: number;
  totalPages: number;
  total: number;
  pageSize: number;
  loading: boolean;
  onPageChange: (nextPage: number) => void;
}

function PaginationBar({
  testId,
  page,
  totalPages,
  total,
  pageSize,
  loading,
  onPageChange,
}: PaginationBarProps) {
  const barRef = useRef<HTMLDivElement | null>(null);
  const [barWidth, setBarWidth] = useState<number>(() =>
    typeof window === "undefined"
      ? 800
      : window.innerWidth >= 1024
        ? Math.max(420, window.innerWidth - 420)
        : window.innerWidth - 32
  );

  const hasRows = total > 0;
  useEffect(() => {
    const el = barRef.current;
    if (!hasRows || !el) return;
    const syncWidth = () => {
      const w = el.getBoundingClientRect().width;
      if (w > 0) setBarWidth(w);
    };
    syncWidth();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w && w > 0) setBarWidth(w);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [hasRows]);

  if (!hasRows) return null;
  const startIdx = (page - 1) * pageSize + 1;
  const endIdx = Math.min(page * pageSize, total);
  const siblingRadius = siblingRadiusForWidth(barWidth);
  const tokens = buildPaginationTokens(page, totalPages, siblingRadius);
  const showJump10 = totalPages >= LARGE_LIST_JUMP_THRESHOLD;

  return (
    <div
      ref={barRef}
      data-testid={testId}
      className="space-y-2 rounded-2xl border border-white/10 bg-white/[0.03] px-4 py-2.5 text-xs"
    >
      <div className="text-center text-[11px] text-zinc-400">
        Showing <span className="font-semibold text-white">{startIdx.toLocaleString()}–{endIdx.toLocaleString()}</span> of{" "}
        <span className="font-semibold text-white">{total.toLocaleString()}</span> · Page{" "}
        <span className="font-semibold text-white">{page}</span> of{" "}
        <span className="font-semibold text-white">{totalPages}</span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            aria-label="Previous page"
            disabled={page <= 1 || loading}
            onClick={() => onPageChange(page - 1)}
            className="inline-flex items-center gap-1 rounded-xl border border-white/12 bg-white/6 px-3 py-1.5 font-semibold text-zinc-100 hover:bg-white/12 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
            <span>Previous</span>
          </button>

          {showJump10 && (
            <button
              type="button"
              aria-label="Back 10 pages"
              title={`Jump back to page ${Math.max(1, page - 10)}`}
              disabled={page <= 1 || loading}
              onClick={() => onPageChange(Math.max(1, page - 10))}
              className="rounded-xl border border-white/12 bg-white/6 px-2.5 py-1.5 font-semibold tabular-nums text-zinc-200 hover:bg-white/12 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              -10
            </button>
          )}
        </div>

        <nav
          aria-label="Pagination pages"
          className="order-3 flex w-full flex-wrap items-center justify-center gap-1 sm:order-none sm:w-auto sm:min-w-0 sm:flex-1"
        >
          {tokens.map((token) =>
            typeof token === "number" ? (
              <button
                key={token}
                type="button"
                aria-label={`Page ${token}`}
                aria-current={token === page ? "page" : undefined}
                disabled={loading}
                onClick={() => {
                  if (token !== page) onPageChange(token);
                }}
                className={`min-w-8 rounded-lg border px-2.5 py-1.5 font-semibold tabular-nums transition-colors cursor-pointer disabled:cursor-not-allowed ${
                  token === page
                    ? "border-cyan-400/60 bg-cyan-500 text-slate-950 shadow-sm shadow-cyan-500/25"
                    : "border-white/10 bg-white/5 text-zinc-200 hover:bg-white/12"
                }`}
              >
                {token}
              </button>
            ) : (
              <span
                key={token}
                aria-hidden="true"
                className="px-1.5 py-1 font-semibold text-zinc-500 select-none"
              >
                …
              </span>
            )
          )}
        </nav>

        <div className="flex shrink-0 items-center gap-1.5">
          {showJump10 && (
            <button
              type="button"
              aria-label="Forward 10 pages"
              title={`Jump forward to page ${Math.min(totalPages, page + 10)}`}
              disabled={page >= totalPages || loading}
              onClick={() => onPageChange(Math.min(totalPages, page + 10))}
              className="rounded-xl border border-white/12 bg-white/6 px-2.5 py-1.5 font-semibold tabular-nums text-zinc-200 hover:bg-white/12 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              +10
            </button>
          )}

          <button
            type="button"
            aria-label="Next page"
            disabled={page >= totalPages || loading}
            onClick={() => onPageChange(page + 1)}
            className="inline-flex items-center gap-1 rounded-xl border border-white/12 bg-white/6 px-3 py-1.5 font-semibold text-zinc-100 hover:bg-white/12 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            <span>Next</span>
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

interface CatalogBrowsePageProps {
  mediaType: "movie" | "tv";
  providers: ProviderSummary[];
  syncStatus: SyncStatus | null;
  sortBy: string;
  onSortChange: (sort: string) => void;
  onSelectMedia: (item: MediaItem, preferredProviderId?: string) => void;
  onGoToSetup: () => void;
  onGoToSearch: () => void;
  onCatalogUpdated?: () => void;
  refreshSignal: number;
}

export function CatalogBrowsePage({
  mediaType,
  providers,
  syncStatus,
  sortBy,
  onSortChange,
  onSelectMedia,
  onGoToSetup,
  onGoToSearch,
  onCatalogUpdated,
  refreshSignal,
}: CatalogBrowsePageProps) {
  const topAnchorRef = useRef<HTMLDivElement | null>(null);
  const [query, setQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("");
  const [genreFilter, setGenreFilter] = useState("");
  const [contentRatingFilter, setContentRatingFilter] = useState("");
  const [ratingReasonFilter, setRatingReasonFilter] = useState("");
  const [minRating, setMinRating] = useState("");
  const [enabledOnly, setEnabledOnly] = useState(true);
  const [ownedOnly, setOwnedOnly] = useState(false);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [dateNightOpen, setDateNightOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<MediaItem[]>([]);
  const [total, setTotal] = useState(0);
  const [facets, setFacets] = useState<CatalogFacets>(EMPTY_FACETS);
  const [remoteFetched, setRemoteFetched] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.browseCatalog({
        media_type: mediaType,
        query: query.trim() || undefined,
        provider_id: providerFilter || undefined,
        enabled_only: enabledOnly,
        genre: genreFilter || undefined,
        content_rating: contentRatingFilter || undefined,
        rating_reason: ratingReasonFilter || undefined,
        min_rating: minRating ? Number(minRating) : undefined,
        owned_only: ownedOnly,
        watchlist_only: watchlistOnly,
        sort_by: sortBy,
        client_id: sortBy === "random" ? getOrCreateClientDeviceKey() : undefined,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      });
      setItems(res.items);
      setTotal(res.total);
      setRemoteFetched(Boolean(res.remote_fetched));
      if (res.remote_fetched) {
        onCatalogUpdated?.();
      }
      if (res.facets) {
        setFacets(res.facets);
      } else {
        setFacets({
          providers: [],
          genres: res.genres.map((g) => ({ value: g, label: g, count: 0 })),
          content_ratings: (res.content_ratings ?? []).map((c) => ({
            value: c,
            label: `Rated ${c}`,
            count: 0,
          })),
          rating_ranges: [],
          rating_reasons: (res.rating_reasons ?? []).map((r) => ({
            value: r,
            label: r,
            count: 0,
            exclude_count: 0,
          })),
          min_ratings: [],
        });
      }
      const computedPages = Math.max(1, Math.ceil(res.total / PAGE_SIZE));
      if (page > computedPages) {
        setPage(computedPages);
      }
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [
    contentRatingFilter,
    enabledOnly,
    genreFilter,
    mediaType,
    minRating,
    ownedOnly,
    page,
    providerFilter,
    query,
    ratingReasonFilter,
    sortBy,
    watchlistOnly,
  ]);

  useEffect(() => {
    if (!query.trim()) {
      void loadCatalog();
      return;
    }
    const t = window.setTimeout(() => {
      void loadCatalog();
    }, 400);
    return () => window.clearTimeout(t);
  }, [loadCatalog, query, refreshSignal]);

  const providerOptions = ensureSelectedOption(
    [
      { value: "", label: "All Providers" },
      ...facets.providers.map((p) => ({
        value: p.value,
        label: p.label,
        dotColor: p.dot_color,
        badge: String(p.count),
      })),
    ],
    providerFilter,
    providers.find((p) => p.id === providerFilter)?.name ?? providerFilter
  );

  const genreOptions = ensureSelectedOption(
    [
      { value: "", label: "All Genres" },
      ...facets.genres.map((g) => ({
        value: g.value,
        label: g.label,
        badge: String(g.count),
      })),
    ],
    genreFilter,
    genreFilter
  );

  const starRatingOptions = ensureSelectedOption(
    [
      { value: "", label: "Any Stars" },
      ...facets.min_ratings.map((m) => ({
        value: m.value,
        label: m.label,
        badge: String(m.count),
      })),
    ],
    minRating,
    `${minRating}.0+ Stars`
  );

  const sortOptions: SelectOption[] = [
    { value: "popularity", label: "Sort: Most Popular" },
    { value: "rating", label: "Sort: Highest Rated" },
    { value: "title", label: "Sort: Alphabetical (A–Z)" },
    { value: "title_desc", label: "Sort: Alphabetical (Z–A)" },
    { value: "newest", label: "Sort: Newest Release" },
    { value: "oldest", label: "Sort: Oldest Release" },
    { value: "most_voted", label: "Sort: Most Reviewed" },
    { value: "random", label: "Sort: Random Shuffle" },
  ];

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const handlePageChange = (nextPage: number, scrollTop = false) => {
    const clamped = Math.max(1, Math.min(totalPages, nextPage));
    setPage(clamped);
    if (scrollTop) {
      topAnchorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const isTV = mediaType === "tv";
  const hasActiveFilters = Boolean(
    query.trim() ||
      providerFilter ||
      genreFilter ||
      contentRatingFilter ||
      ratingReasonFilter ||
      minRating ||
      ownedOnly ||
      watchlistOnly
  );

  const clearAllFilters = () => {
    setQuery("");
    setProviderFilter("");
    setGenreFilter("");
    setContentRatingFilter("");
    setRatingReasonFilter("");
    setMinRating("");
    setOwnedOnly(false);
    setWatchlistOnly(false);
    setPage(1);
  };

  const contentRatingOptions = ensureSelectedOption(
    [
      { value: "", label: "All Content Ratings" },
      ...facets.rating_ranges.map((r) => ({
        value: r.value,
        label: r.label,
        group: "Rating Range",
        badge: String(r.count),
      })),
      ...facets.content_ratings.map((c) => ({
        value: c.value,
        label: c.label,
        group: "Exact Rating",
        badge: String(c.count),
      })),
    ],
    contentRatingFilter,
    contentRatingFilter.includes(":") ? contentRatingFilter : `Rated ${contentRatingFilter}`
  );

  const ratingReasonOptions = ensureSelectedOption(
    [
      { value: "", label: "All Rating Reasons" },
      ...facets.rating_reasons.map((reason) => ({
        value: `include:${reason.value}`,
        label: `Has: ${reason.label}`,
        group: "Include Advisory",
        badge: String(reason.count),
      })),
      ...facets.rating_reasons
        .filter((reason) => (reason.exclude_count ?? 0) > 0)
        .map((reason) => ({
          value: `exclude:${reason.value}`,
          label: `Hide: ${reason.label}`,
          group: "Exclude Advisory",
          badge: String(reason.exclude_count),
        })),
    ],
    ratingReasonFilter,
    ratingReasonFilter.replace(/^include:/, "Has: ").replace(/^exclude:/, "Hide: ")
  );

  const handleDateNightMediaUpdated = useCallback(
    (updated: MediaItem) => {
      setItems((prev) =>
        watchlistOnly && !updated.in_watchlist
          ? prev.filter((it) => it.id !== updated.id)
          : prev.map((it) => (it.id === updated.id ? updated : it))
      );
      onCatalogUpdated?.();
      if (watchlistOnly) {
        void loadCatalog();
      }
    },
    [watchlistOnly, onCatalogUpdated, loadCatalog]
  );

  return (
    <div ref={topAnchorRef} className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-cyan-300 text-xs font-semibold uppercase tracking-wider">
            {isTV ? <Tv className="h-4 w-4" /> : <Film className="h-4 w-4" />}
            <span>Local Household Catalog</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-white">
            {isTV ? "Browse Available TV Shows" : "Browse Available Movies"}
          </h1>
          <p className="mt-0.5 text-xs text-zinc-400">
            Instant search &amp; filtering from your local SQLite database ({total} matching titles, {PAGE_SIZE} per page)
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-expanded={dateNightOpen}
            onClick={() => setDateNightOpen((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-bold transition-colors cursor-pointer ${
              dateNightOpen
                ? "border-rose-400/60 bg-rose-500/25 text-rose-100"
                : "border-rose-400/35 bg-rose-500/12 text-rose-200 hover:bg-rose-500/20"
            }`}
          >
            <Heart className="h-3.5 w-3.5 fill-current" />
            <span>Date Night</span>
          </button>

          <button
            type="button"
            onClick={() => void loadCatalog()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/12 bg-white/5 px-3 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Filters Toolbar */}
      <div className="glass-panel rounded-3xl p-4 space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
              placeholder={`Search or filter ${isTV ? "shows" : "movies"} (auto-fetches if missing)…`}
              className="w-full rounded-xl border border-white/12 bg-[#0d111b] py-2 pl-10 pr-3 text-sm text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
            />
          </div>

          <SelectDropdown
            ariaLabel="Filter by provider"
            value={providerFilter}
            options={providerOptions}
            onChange={(val) => {
              setProviderFilter(val);
              setPage(1);
            }}
          />

          <SelectDropdown
            ariaLabel="Filter by genre"
            value={genreFilter}
            options={genreOptions}
            onChange={(val) => {
              setGenreFilter(val);
              setPage(1);
            }}
          />

          <SelectDropdown
            ariaLabel="Filter by content rating"
            value={contentRatingFilter}
            options={contentRatingOptions}
            onChange={(val) => {
              setContentRatingFilter(val);
              setPage(1);
            }}
          />

          <SelectDropdown
            ariaLabel="Filter by rating reasons"
            value={ratingReasonFilter}
            options={ratingReasonOptions}
            onChange={(val) => {
              setRatingReasonFilter(val);
              setPage(1);
            }}
          />

          <SelectDropdown
            ariaLabel="Minimum star rating"
            value={minRating}
            options={starRatingOptions}
            onChange={(val) => {
              setMinRating(val);
              setPage(1);
            }}
          />

          <SelectDropdown
            ariaLabel="Sort catalog"
            value={sortBy}
            options={sortOptions}
            onChange={(val) => {
              onSortChange(val);
              setPage(1);
            }}
          />
        </div>

        {/* Toggle Chips */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setEnabledOnly((v) => !v);
              setPage(1);
            }}
            className={`rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              enabledOnly
                ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-100"
                : "border-white/10 bg-white/5 text-zinc-300 hover:bg-white/10"
            }`}
          >
            Household Providers Only
          </button>

          <button
            type="button"
            onClick={() => {
              setOwnedOnly((v) => !v);
              setPage(1);
            }}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              ownedOnly
                ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-100"
                : "border-white/10 bg-white/5 text-zinc-300 hover:bg-white/10"
            }`}
          >
            <Tv className="h-3.5 w-3.5" />
            <span>Owned on Apple TV</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setWatchlistOnly((v) => !v);
              setPage(1);
            }}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              watchlistOnly
                ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-100"
                : "border-white/10 bg-white/5 text-zinc-300 hover:bg-white/10"
            }`}
          >
            <Bookmark className="h-3.5 w-3.5" />
            <span>Watchlist</span>
          </button>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={clearAllFilters}
              className="rounded-xl border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-white/10 hover:text-white transition-colors cursor-pointer"
            >
              Clear Filters
            </button>
          )}
        </div>
      </div>

      {dateNightOpen && (
        <DateNightPanel
          mediaType={mediaType}
          filters={{
            provider_id: providerFilter || undefined,
            enabled_only: enabledOnly,
            genre: genreFilter || undefined,
            content_rating: contentRatingFilter || undefined,
            rating_reason: ratingReasonFilter || undefined,
            min_rating: minRating ? Number(minRating) : undefined,
            owned_only: ownedOnly,
            watchlist_only: watchlistOnly,
          }}
          refreshSignal={refreshSignal}
          onMediaUpdated={handleDateNightMediaUpdated}
          onSelectMedia={onSelectMedia}
          onClose={() => setDateNightOpen(false)}
        />
      )}

      {/* Top Pagination Controls */}
      <PaginationBar
        testId="catalog-pagination-top"
        page={page}
        totalPages={totalPages}
        total={total}
        pageSize={PAGE_SIZE}
        loading={loading}
        onPageChange={(nextPage) => handlePageChange(nextPage, false)}
      />

      {/* Results Grid or Helpful Empty State */}
      {loading && items.length === 0 ? (
        <div className="py-16 text-center text-sm text-zinc-400">
          {query.trim().length >= 2 && syncStatus?.tmdb_configured
            ? "Searching local catalog & fetching missing metadata…"
            : "Loading local catalog…"}
        </div>
      ) : items.length === 0 ? (
        <div className="glass-panel rounded-3xl p-8 text-center">
          <Sparkles className="mx-auto h-9 w-9 text-cyan-300/80" />
          <h2 className="mt-3 text-base font-semibold text-white">
            {remoteFetched
              ? `Fetched matching ${isTV ? "TV shows" : "movies"} into SQLite`
              : syncStatus?.tmdb_configured
                ? `No ${isTV ? "TV shows" : "movies"} matched your filters yet`
                : "Catalog Sync Waiting for TMDB API Key"}
          </h2>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
            {remoteFetched
              ? "Metadata, providers, ratings, and advisories were saved locally, though none matched your active household providers or filters."
              : syncStatus?.tmdb_configured
                ? "Try broadening your filters, running a search to ingest new titles, or triggering a polite catalog sync batch in Setup."
                : "You can already control every Apple TV, browse YouTube videos, and launch apps. Add your free TMDB key in Setup to gently populate Browse Movies and Browse TV Shows."}
          </p>
          <div className="mt-5 flex flex-wrap justify-center gap-2.5">
            {remoteFetched && (enabledOnly || providerFilter) && (
              <button
                type="button"
                onClick={() => {
                  setEnabledOnly(false);
                  setProviderFilter("");
                  setPage(1);
                }}
                className="rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
              >
                Show All Providers
              </button>
            )}
            {!syncStatus?.tmdb_configured && (
              <button
                type="button"
                onClick={onGoToSetup}
                className="rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
              >
                Configure TMDB in Setup
              </button>
            )}
            <button
              type="button"
              onClick={onGoToSearch}
              className="rounded-xl border border-white/15 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 cursor-pointer"
            >
              Search YouTube &amp; Titles
            </button>
          </div>
        </div>
      ) : (
        <>
          <div
            data-testid="catalog-results-grid"
            className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5"
          >
            {items.map((item) => (
              <MediaCard
                key={item.id}
                item={item}
                onSelect={(selected) =>
                  onSelectMedia(selected, providerFilter || (ownedOnly ? "apple_tv" : undefined))
                }
              />
            ))}
          </div>

          <PaginationBar
            testId="catalog-pagination-bottom"
            page={page}
            totalPages={totalPages}
            total={total}
            pageSize={PAGE_SIZE}
            loading={loading}
            onPageChange={(nextPage) => handlePageChange(nextPage, true)}
          />
        </>
      )}
    </div>
  );
}
