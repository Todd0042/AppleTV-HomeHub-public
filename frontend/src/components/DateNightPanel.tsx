import {
  Bookmark,
  ChevronDown,
  ChevronUp,
  Dices,
  Film,
  Heart,
  History,
  Play,
  RotateCcw,
  Sparkles,
  Star,
  Trash2,
  Tv,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api, artworkUrl } from "../api/client";
import type { DateNightHistoryEntry, DateNightPickResult, MediaItem } from "../types";

const DATE_NIGHT_STORAGE_KEY = "appletv_homehub_date_night_v1";

interface DateNightPanelProps {
  mediaType: "movie" | "tv";
  filters: {
    provider_id?: string;
    enabled_only: boolean;
    genre?: string;
    content_rating?: string;
    rating_reason?: string;
    min_rating?: number;
    owned_only: boolean;
    watchlist_only: boolean;
  };
  refreshSignal?: number;
  onMediaUpdated?: (item: MediaItem) => void;
  onSelectMedia: (item: MediaItem, preferredProviderId?: string) => void;
  onClose: () => void;
}

function readSavedInterests(): { u1: string; u2: string } {
  try {
    const raw = window.localStorage.getItem(DATE_NIGHT_STORAGE_KEY);
    if (!raw) return { u1: "", u2: "" };
    const parsed = JSON.parse(raw) as { u1?: string; u2?: string };
    return { u1: parsed.u1 || "", u2: parsed.u2 || "" };
  } catch {
    return { u1: "", u2: "" };
  }
}

export function DateNightPanel({
  mediaType,
  filters,
  refreshSignal = 0,
  onMediaUpdated,
  onSelectMedia,
  onClose,
}: DateNightPanelProps) {
  const isTV = mediaType === "tv";
  const initial = readSavedInterests();
  const [user1Interests, setUser1Interests] = useState(initial.u1);
  const [user2Interests, setUser2Interests] = useState(initial.u2);
  const [excludeWatched, setExcludeWatched] = useState(true);
  const [excludeIds, setExcludeIds] = useState<string[]>([]);
  const [result, setResult] = useState<DateNightPickResult | null>(null);
  const [history, setHistory] = useState<DateNightHistoryEntry[]>([]);
  const [historyExpanded, setHistoryExpanded] = useState(true);
  const [togglingIds, setTogglingIds] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    try {
      window.localStorage.setItem(
        DATE_NIGHT_STORAGE_KEY,
        JSON.stringify({ u1: user1Interests, u2: user2Interests })
      );
    } catch {
      // ignore storage errors
    }
  }, [user1Interests, user2Interests]);

  // Load persisted Date Night history for active Movies / TV view (and stay synced on watchlist/playback updates)
  useEffect(() => {
    let cancelled = false;
    api
      .getDateNightHistory(mediaType, 25)
      .then((res) => {
        if (!cancelled) {
          setHistory(res.items);
        }
      })
      .catch(() => {
        // non-blocking
      });
    return () => {
      cancelled = true;
    };
  }, [mediaType, refreshSignal]);

  // Reset roll session when switching between Movies and TV Shows or changing interests
  useEffect(() => {
    setExcludeIds([]);
    setResult(null);
    setErrorMsg("");
  }, [mediaType, user1Interests, user2Interests, excludeWatched]);

  const runPick = async (nextExcluded: string[]) => {
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await api.pickDateNight({
        media_type: mediaType,
        user1_interests: user1Interests,
        user2_interests: user2Interests,
        provider_id: filters.provider_id,
        enabled_only: filters.enabled_only,
        genre: filters.genre,
        content_rating: filters.content_rating,
        rating_reason: filters.rating_reason,
        min_rating: filters.min_rating,
        owned_only: filters.owned_only,
        watchlist_only: filters.watchlist_only,
        exclude_watched: excludeWatched,
        exclude_ids: nextExcluded,
      });
      setResult(res);
      if (Array.isArray(res.history)) {
        setHistory(res.history);
      }
      if (res.item) {
        setExcludeIds(res.cycled ? [res.item.id] : [...nextExcluded, res.item.id]);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed finding a Date Night pick.");
    } finally {
      setLoading(false);
    }
  };

  const handleToggleWatchlist = async (target: MediaItem) => {
    setTogglingIds((prev) => ({ ...prev, [target.id]: true }));
    try {
      const res = await api.updateMediaFlags(target.id, { in_watchlist: !target.in_watchlist });
      const updated = res.item;
      setResult((prev) =>
        prev?.item?.id === updated.id ? { ...prev, item: updated } : prev
      );
      setHistory((prev) =>
        prev.map((entry) =>
          entry.media_id === updated.id ? { ...entry, item: updated } : entry
        )
      );
      onMediaUpdated?.(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed updating Watchlist.");
    } finally {
      setTogglingIds((prev) => ({ ...prev, [target.id]: false }));
    }
  };

  const handleRemoveHistoryItem = async (mediaId: string) => {
    try {
      await api.removeDateNightHistoryItem(mediaId);
      setHistory((prev) => prev.filter((entry) => entry.media_id !== mediaId));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed removing history entry.");
    }
  };

  const handleClearHistory = async () => {
    try {
      await api.clearDateNightHistory(mediaType);
      setHistory([]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed clearing Date Night history.");
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void runPick([]);
  };

  const winner = result?.item ?? null;
  const poster = artworkUrl(winner?.poster_path, "w342");

  const tierLabel: Record<DateNightPickResult["match_tier"], string> = {
    both: "Matched both partners' interests",
    partial: "Best overlap across your preferences",
    single: "Matched your entered interests",
    random: "Random surprise from active filters",
    none: "No matching titles found",
  };

  return (
    <section
      data-testid="date-night-panel"
      aria-label="Date Night random preference picker"
      className="glass-panel rounded-3xl border border-rose-400/30 bg-gradient-to-br from-rose-500/[0.08] via-[#101625]/95 to-cyan-500/[0.06] p-4 sm:p-5 space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-rose-300">
            <Heart className="h-3.5 w-3.5 fill-current" />
            <span>Date Night · {isTV ? "TV Shows" : "Movies"}</span>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">
            Enter both people&apos;s moods, genres, decades, or themes—then roll a random new{" "}
            {isTV ? "series" : "movie"} inside your active Browse filters.
          </p>
        </div>

        <button
          type="button"
          aria-label="Close Date Night panel"
          onClick={onClose}
          className="rounded-xl border border-white/10 bg-white/5 p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block space-y-1">
            <span className="text-[11px] font-semibold text-zinc-300">Person 1 Interests</span>
            <input
              type="text"
              value={user1Interests}
              onChange={(e) => setUser1Interests(e.target.value)}
              placeholder="e.g. sci-fi, heist, 90s action…"
              className="w-full rounded-xl border border-white/12 bg-[#0d111b] px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-rose-400/60 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-[11px] font-semibold text-zinc-300">Person 2 Interests</span>
            <input
              type="text"
              value={user2Interests}
              onChange={(e) => setUser2Interests(e.target.value)}
              placeholder="e.g. comedy, mystery, romance…"
              className="w-full rounded-xl border border-white/12 bg-[#0d111b] px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <button
            type="button"
            onClick={() => setExcludeWatched((v) => !v)}
            className={`rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              excludeWatched
                ? "border-emerald-400/45 bg-emerald-500/15 text-emerald-100"
                : "border-white/10 bg-white/5 text-zinc-300 hover:bg-white/10"
            }`}
          >
            {excludeWatched ? "Unwatched Only (Something New)" : "Include Already Watched"}
          </button>

          <div className="flex items-center gap-2">
            {(user1Interests || user2Interests) && (
              <button
                type="button"
                onClick={() => {
                  setUser1Interests("");
                  setUser2Interests("");
                }}
                className="rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-white/10 cursor-pointer"
              >
                Clear Interests
              </button>
            )}

            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-rose-500 to-cyan-500 px-4 py-2 text-xs font-extrabold text-slate-950 shadow-md shadow-rose-500/20 hover:brightness-110 disabled:opacity-50 cursor-pointer"
            >
              <Dices className="h-4 w-4" />
              <span>{loading ? "Rolling…" : `Find Something New (${isTV ? "TV" : "Movie"})`}</span>
            </button>
          </div>
        </div>
      </form>

      {errorMsg && (
        <div className="rounded-2xl border border-rose-400/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
          {errorMsg}
        </div>
      )}

      {result && !winner && (
        <div className="rounded-2xl border border-amber-400/25 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
          No {isTV ? "TV shows" : "movies"} matched those interests inside your active filters. Try
          broadening keywords, allowing already watched titles, or relaxing content/provider filters.
        </div>
      )}

      {winner && result && (
        <div
          data-testid="date-night-winner"
          className="flex flex-col gap-4 rounded-2xl border border-white/15 bg-[#0c111d]/90 p-3.5 sm:flex-row sm:items-center"
        >
          <div className="flex shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/10 bg-white/5 w-24 h-36">
            {poster ? (
              <img src={poster} alt={winner.title} className="h-full w-full object-cover" />
            ) : isTV ? (
              <Tv className="h-8 w-8 text-zinc-500" />
            ) : (
              <Film className="h-8 w-8 text-zinc-500" />
            )}
          </div>

          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-400/35 bg-rose-500/15 px-2.5 py-0.5 text-[10px] font-semibold text-rose-200">
                <Sparkles className="h-2.5 w-2.5" />
                <span>{tierLabel[result.match_tier]}</span>
              </span>
              {result.candidate_count > 1 && (
                <span className="text-[11px] text-zinc-400">
                  Random pick from {result.candidate_count.toLocaleString()} matches
                </span>
              )}
            </div>

            <div>
              <h3 className="text-base font-bold text-white">{winner.title}</h3>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-zinc-400">
                {winner.release_year && <span>{winner.release_year}</span>}
                {winner.rating > 0 && (
                  <span className="inline-flex items-center gap-1 text-amber-300 font-semibold">
                    <Star className="h-3 w-3 fill-current" />
                    {winner.rating.toFixed(1)}
                  </span>
                )}
                {winner.content_rating && (
                  <span className="rounded border border-white/15 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-200">
                    {winner.content_rating}
                  </span>
                )}
                {winner.genres.length > 0 && <span>{winner.genres.slice(0, 3).join(" · ")}</span>}
              </div>
            </div>

            {(result.matched_user1.length > 0 || result.matched_user2.length > 0) && (
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                {result.matched_user1.length > 0 && (
                  <span className="rounded-lg border border-rose-400/30 bg-rose-500/10 px-2 py-0.5 text-rose-200">
                    Person 1: {result.matched_user1.join(", ")}
                  </span>
                )}
                {result.matched_user2.length > 0 && (
                  <span className="rounded-lg border border-cyan-400/30 bg-cyan-500/10 px-2 py-0.5 text-cyan-200">
                    Person 2: {result.matched_user2.join(", ")}
                  </span>
                )}
              </div>
            )}

            <p className="line-clamp-2 text-xs text-zinc-300">
              {winner.overview || "No description available."}
            </p>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => onSelectMedia(winner, filters.provider_id)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                <span>Open &amp; Play</span>
              </button>

              <button
                type="button"
                disabled={Boolean(togglingIds[winner.id])}
                onClick={() => void handleToggleWatchlist(winner)}
                aria-label={`Toggle Watchlist for ${winner.title}`}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-50 cursor-pointer ${
                  winner.in_watchlist
                    ? "border-indigo-400/50 bg-indigo-500/25 text-indigo-100 hover:bg-indigo-500/35"
                    : "border-white/15 bg-white/8 text-zinc-200 hover:bg-white/15"
                }`}
              >
                <Bookmark className={`h-3.5 w-3.5 ${winner.in_watchlist ? "fill-current" : ""}`} />
                <span>{winner.in_watchlist ? "In Watchlist" : "Add to Watchlist"}</span>
              </button>

              <button
                type="button"
                disabled={loading}
                onClick={() => void runPick(excludeIds)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/8 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-50 cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Roll Another</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Date Night History — save liked rolls or watched picks directly to Watchlist for easy rewatching */}
      <div
        data-testid="date-night-history"
        className="rounded-2xl border border-white/10 bg-[#0b101b]/80 p-3.5 space-y-2.5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => setHistoryExpanded((v) => !v)}
            className="inline-flex items-center gap-2 text-xs font-bold text-zinc-200 hover:text-white cursor-pointer"
          >
            <History className="h-3.5 w-3.5 text-rose-300" />
            <span>
              Date Night History ({history.length})
            </span>
            {historyExpanded ? (
              <ChevronUp className="h-3.5 w-3.5 text-zinc-400" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5 text-zinc-400" />
            )}
          </button>

          {history.length > 0 && (
            <button
              type="button"
              onClick={() => void handleClearHistory()}
              aria-label="Clear Date Night History"
              className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-[11px] font-medium text-zinc-400 hover:bg-rose-500/15 hover:text-rose-200 cursor-pointer"
            >
              <Trash2 className="h-3 w-3" />
              <span>Clear History</span>
            </button>
          )}
        </div>

        {historyExpanded && (
          <>
            <p className="text-[11px] text-zinc-400">
              Loved something you watched together? Save it straight to your shared Watchlist to find and rewatch anytime.
            </p>

            {history.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/10 px-3 py-2.5 text-xs text-zinc-500">
                No Date Night rolls yet for {isTV ? "TV Shows" : "Movies"}—roll above to start building your shared history.
              </div>
            ) : (
              <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                {history.map((entry) => {
                  const thumb = artworkUrl(entry.item.poster_path, "w185");
                  return (
                    <div
                      key={entry.media_id}
                      data-testid="date-night-history-item"
                      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2"
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-2.5">
                        <div className="flex h-12 w-8 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-white/10 bg-white/5">
                          {thumb ? (
                            <img src={thumb} alt={entry.item.title} className="h-full w-full object-cover" />
                          ) : isTV ? (
                            <Tv className="h-4 w-4 text-zinc-500" />
                          ) : (
                            <Film className="h-4 w-4 text-zinc-500" />
                          )}
                        </div>

                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate text-xs font-semibold text-white">
                              {entry.item.title}
                            </span>
                            {entry.item.release_year && (
                              <span className="text-[11px] text-zinc-400">
                                ({entry.item.release_year})
                              </span>
                            )}
                            {entry.watched && (
                              <span className="rounded-full border border-emerald-400/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-200">
                                Watched
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                            <span>{tierLabel[entry.match_tier]}</span>
                            {entry.matched_user1.length > 0 && (
                              <span className="text-rose-200/90">P1: {entry.matched_user1.join(", ")}</span>
                            )}
                            {entry.matched_user2.length > 0 && (
                              <span className="text-cyan-200/90">P2: {entry.matched_user2.join(", ")}</span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          disabled={Boolean(togglingIds[entry.media_id])}
                          onClick={() => void handleToggleWatchlist(entry.item)}
                          aria-label={`Toggle Watchlist for ${entry.item.title}`}
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors disabled:opacity-50 cursor-pointer ${
                            entry.item.in_watchlist
                              ? "border-indigo-400/50 bg-indigo-500/25 text-indigo-100 hover:bg-indigo-500/35"
                              : "border-white/12 bg-white/5 text-zinc-200 hover:bg-white/15"
                          }`}
                        >
                          <Bookmark className={`h-3 w-3 ${entry.item.in_watchlist ? "fill-current" : ""}`} />
                          <span>{entry.item.in_watchlist ? "In Watchlist" : "Add to Watchlist"}</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => onSelectMedia(entry.item, filters.provider_id)}
                          aria-label={`Open ${entry.item.title}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-cyan-400/35 bg-cyan-500/15 px-2.5 py-1 text-[11px] font-semibold text-cyan-100 hover:bg-cyan-500/25 cursor-pointer"
                        >
                          <Play className="h-3 w-3 fill-current" />
                          <span>Open</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => void handleRemoveHistoryItem(entry.media_id)}
                          aria-label={`Remove ${entry.item.title} from Date Night history`}
                          className="rounded-lg border border-white/10 bg-white/5 p-1 text-zinc-400 hover:bg-white/10 hover:text-white cursor-pointer"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
