import { History, Play, Search, Youtube } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { MediaCard } from "../components/MediaCard";
import type { AppleTVDevice, MediaItem, PlayHistoryItem, YouTubeVideo } from "../types";

interface SearchPageProps {
  activeDevice: AppleTVDevice | undefined;
  onSelectMedia: (item: MediaItem) => void;
  onLaunchYouTube: (video: YouTubeVideo) => Promise<void>;
  onGoToSetup: () => void;
  onCatalogUpdated?: () => void;
}

export function SearchPage({
  activeDevice,
  onSelectMedia,
  onLaunchYouTube,
  onGoToSetup,
  onCatalogUpdated,
}: SearchPageProps) {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [tmdbConfigured, setTmdbConfigured] = useState(true);
  const [mediaResults, setMediaResults] = useState<MediaItem[]>([]);
  const [youtubeResults, setYoutubeResults] = useState<YouTubeVideo[]>([]);
  const [youtubeError, setYoutubeError] = useState("");
  const [history, setHistory] = useState<PlayHistoryItem[]>([]);
  const [hasSearched, setHasSearched] = useState(false);

  useEffect(() => {
    api
      .getHistory()
      .then((res) => setHistory(res.items))
      .catch(() => undefined);
  }, []);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = query.trim();
    if (!clean) return;
    setSearching(true);
    setHasSearched(true);
    setYoutubeError("");
    try {
      const res = await api.unifiedSearch(clean, true, true);
      setTmdbConfigured(res.tmdb_configured);
      setMediaResults(res.media);
      setYoutubeResults(res.youtube);
      setYoutubeError(res.youtube_error);
      if (res.media.length > 0) {
        onCatalogUpdated?.();
      }
    } catch {
      setMediaResults([]);
      setYoutubeResults([]);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">Universal Search &amp; YouTube</h1>
        <p className="mt-1 text-xs text-zinc-400">
          Search across Movies, TV Shows, Episodes, and YouTube videos—and launch directly on{" "}
          <span className="text-cyan-300 font-semibold">{activeDevice?.name ?? "your Apple TV"}</span>.
        </p>
      </div>

      <form onSubmit={handleSearch} className="glass-panel flex flex-col gap-2.5 rounded-3xl p-3 sm:flex-row">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search any movie, TV series, or YouTube video…"
            className="w-full rounded-2xl border border-white/10 bg-[#0c1019] py-3 pl-11 pr-4 text-sm text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
          />
        </div>
        <button
          type="submit"
          disabled={searching}
          className="rounded-2xl bg-cyan-500 px-6 py-3 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50 cursor-pointer"
        >
          {searching ? "Searching…" : "Search Everything"}
        </button>
      </form>

      {!tmdbConfigured && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-400/25 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
          <span>
            YouTube search works immediately with zero keys. Add your free TMDB key in Setup to also query live Movies &amp; TV Shows.
          </span>
          <button
            type="button"
            onClick={onGoToSetup}
            className="rounded-xl bg-amber-400 px-3 py-1.5 font-bold text-slate-950 hover:bg-amber-300 cursor-pointer"
          >
            Add TMDB Key
          </button>
        </div>
      )}

      {/* Movies & TV Results */}
      {hasSearched && mediaResults.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-300">
            Movies &amp; TV Shows ({mediaResults.length})
          </h2>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5">
            {mediaResults.map((item) => (
              <MediaCard key={item.id} item={item} onSelect={onSelectMedia} />
            ))}
          </div>
        </section>
      )}

      {/* YouTube Results */}
      {hasSearched && (
        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <Youtube className="h-4 w-4 text-rose-500" />
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-300">
              YouTube Videos ({youtubeResults.length})
            </h2>
          </div>

          {youtubeError && (
            <div className="rounded-2xl border border-rose-400/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {youtubeError}
            </div>
          )}

          {youtubeResults.length === 0 && !searching && !youtubeError ? (
            <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-xs text-zinc-400">
              No YouTube videos found for &ldquo;{query}&rdquo;.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {youtubeResults.map((vid) => (
                <div
                  key={vid.video_id}
                  className="glass-panel flex flex-col justify-between overflow-hidden rounded-2xl transition-colors hover:border-rose-400/45"
                >
                  <div className="relative aspect-video bg-black/50">
                    {vid.thumbnail && (
                      <img src={vid.thumbnail} alt={vid.title} className="h-full w-full object-cover" />
                    )}
                    {vid.duration && (
                      <span className="absolute bottom-2 right-2 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                        {vid.duration}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-1 flex-col justify-between p-3.5 gap-3">
                    <div>
                      <div className="line-clamp-2 text-xs font-semibold text-white">{vid.title}</div>
                      <div className="mt-1 text-[11px] text-zinc-400">
                        {vid.channel}
                        {vid.views ? ` · ${vid.views}` : ""}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void onLaunchYouTube(vid)}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-rose-500/20 px-3 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500 hover:text-white transition-colors cursor-pointer"
                    >
                      <Play className="h-3.5 w-3.5 fill-current" />
                      <span>Play on {activeDevice?.name ?? "Apple TV"}</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Recent Launch History */}
      {history.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-center gap-2 text-zinc-400">
            <History className="h-4 w-4" />
            <h2 className="text-sm font-semibold uppercase tracking-wider">Recently Sent to TVs</h2>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {history.slice(0, 9).map((h) => (
              <div
                key={h.id}
                className="flex items-center justify-between gap-3 rounded-2xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-semibold text-white">{h.title}</div>
                  <div className="truncate text-[11px] text-zinc-400">
                    {h.device_name} · {h.provider_id}
                    {h.subtitle ? ` · ${h.subtitle}` : ""}
                  </div>
                </div>
                <span className="shrink-0 rounded-md bg-white/8 px-2 py-0.5 text-[10px] font-medium text-zinc-300">
                  {h.launch_method}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
