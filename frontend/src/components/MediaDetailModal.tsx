import { Bookmark, Check, Clock, Play, Star, Tv } from "lucide-react";
import { useEffect, useState } from "react";
import { api, artworkUrl } from "../api/client";
import type { AppleTVDevice, EpisodeItem, MediaItem, ProviderSummary } from "../types";
import { Modal } from "./ui/Modal";
import { SelectDropdown } from "./ui/SelectDropdown";

interface MediaDetailModalProps {
  mediaId: string | null;
  preferredProviderId?: string;
  activeDevice: AppleTVDevice | undefined;
  providers: ProviderSummary[];
  onClose: () => void;
  onUpdatedItem: (item: MediaItem) => void;
  onLaunch: (params: {
    providerId: string;
    item: MediaItem;
    seasonNumber?: number;
    episodeNumber?: number;
    subtitle?: string;
  }) => Promise<void>;
}

export function MediaDetailModal({
  mediaId,
  preferredProviderId,
  activeDevice,
  providers,
  onClose,
  onUpdatedItem,
  onLaunch,
}: MediaDetailModalProps) {
  const [item, setItem] = useState<MediaItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [season, setSeason] = useState<number>(1);
  const [episodes, setEpisodes] = useState<EpisodeItem[]>([]);
  const [loadingEpisodes, setLoadingEpisodes] = useState(false);
  const [selectedProviderId, setSelectedProviderId] = useState<string>("");

  useEffect(() => {
    if (!mediaId) {
      setItem(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setSeason(1);
    setEpisodes([]);
    api
      .getMediaDetail(mediaId)
      .then((res) => {
        if (cancelled) return;
        setItem(res.item);
        const preferredMatch =
          preferredProviderId &&
          res.item.providers.some((o) => o.provider_id === preferredProviderId)
            ? preferredProviderId
            : undefined;
        const firstOffer =
          preferredMatch ??
          preferredProviderId ??
          res.item.providers[0]?.provider_id ??
          providers.find((p) => p.enabled)?.id ??
          "netflix";
        setSelectedProviderId(firstOffer);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mediaId, preferredProviderId, providers]);

  useEffect(() => {
    if (!item || item.media_type !== "tv") return;
    let cancelled = false;
    setLoadingEpisodes(true);
    api
      .getSeasonEpisodes(item.id, season)
      .then((res) => {
        if (!cancelled) setEpisodes(res.episodes);
      })
      .catch(() => {
        if (!cancelled) setEpisodes([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingEpisodes(false);
      });
    return () => {
      cancelled = true;
    };
  }, [item, season]);

  const toggleFlag = async (field: "owned_apple_library" | "in_watchlist") => {
    if (!item) return;
    const res = await api.updateMediaFlags(item.id, { [field]: !item[field] });
    setItem(res.item);
    onUpdatedItem(res.item);
  };

  const backdrop = artworkUrl(item?.backdrop_path || item?.poster_path, "w780");
  const seasonCount = Math.max(1, item?.number_of_seasons ?? 1);
  const seasonOptions = Array.from({ length: seasonCount }, (_, i) => ({
    value: String(i + 1),
    label: `Season ${i + 1}`,
  }));

  const orderedOffers = item
    ? [...item.providers].sort((a, b) => {
        if (a.provider_id === preferredProviderId && b.provider_id !== preferredProviderId) return -1;
        if (b.provider_id === preferredProviderId && a.provider_id !== preferredProviderId) return 1;
        return 0;
      })
    : [];

  const enabledProviders = providers.filter((p) => p.enabled);
  const rawProviderIds = orderedOffers.length
    ? orderedOffers.map((o) => o.provider_id)
    : enabledProviders.map((p) => p.id);
  const launchProviderIds = preferredProviderId && !rawProviderIds.includes(preferredProviderId)
    ? [preferredProviderId, ...rawProviderIds]
    : rawProviderIds;
  const launchProviderOptions = launchProviderIds
    .filter((v, idx, arr) => arr.indexOf(v) === idx)
    .map((pid) => {
      const def = providers.find((p) => p.id === pid);
      return {
        value: pid,
        label: def?.name ?? pid,
        dotColor: def?.accent_color,
      };
    });

  return (
    <Modal
      open={Boolean(mediaId)}
      title={item?.title ?? "Loading title…"}
      subtitle={
        item
          ? `${item.media_type === "tv" ? "TV Series" : "Movie"}${item.release_year ? ` · ${item.release_year}` : ""}${
              item.runtime_minutes ? ` · ${item.runtime_minutes}m` : ""
            }`
          : undefined
      }
      onClose={onClose}
      maxWidthClass="max-w-3xl"
      keepRemoteVisible
    >
      {loading || !item ? (
        <div className="py-12 text-center text-sm text-zinc-400">Loading metadata…</div>
      ) : (
        <div className="space-y-6">
          {backdrop && (
            <div className="relative h-48 w-full overflow-hidden rounded-2xl border border-white/10">
              <img src={backdrop} alt={item.title} className="h-full w-full object-cover" />
              <div className="absolute inset-0 bg-gradient-to-t from-[#0f1420] via-black/35 to-transparent" />
              <div className="absolute bottom-3 left-4 right-4 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-1.5">
                  {item.genres.slice(0, 4).map((g) => (
                    <span
                      key={g}
                      className="rounded-lg bg-black/65 px-2.5 py-1 text-[11px] font-medium text-zinc-200 backdrop-blur-sm"
                    >
                      {g}
                    </span>
                  ))}
                </div>
                {item.rating > 0 && (
                  <span className="inline-flex items-center gap-1 rounded-lg bg-black/75 px-2.5 py-1 text-xs font-semibold text-amber-300">
                    <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" />
                    {item.rating.toFixed(1)}
                  </span>
                )}
              </div>
            </div>
          )}

          <p className="text-sm leading-relaxed text-zinc-300">
            {item.overview || "No synopsis available."}
          </p>

          {(item.content_rating || item.rating_reasons.length > 0) && (
            <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5">
              {item.content_rating && (
                <span className="rounded-lg border border-amber-400/40 bg-amber-500/15 px-2.5 py-1 text-xs font-bold text-amber-200">
                  Rated {item.content_rating}
                </span>
              )}
              {item.rating_reasons.map((reason) => (
                <span
                  key={reason}
                  className="rounded-lg border border-white/10 bg-white/6 px-2.5 py-1 text-[11px] font-medium text-zinc-200"
                >
                  {reason}
                </span>
              ))}
            </div>
          )}

          {/* Owned in Apple Library + Watchlist Toggles */}
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              onClick={() => void toggleFlag("owned_apple_library")}
              className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition-colors cursor-pointer ${
                item.owned_apple_library
                  ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-100"
                  : "border-white/12 bg-white/5 text-zinc-300 hover:bg-white/10"
              }`}
            >
              {item.owned_apple_library ? <Check className="h-3.5 w-3.5" /> : <Tv className="h-3.5 w-3.5" />}
              <span>{item.owned_apple_library ? "Owned on Apple TV" : "Mark Owned on Apple TV"}</span>
            </button>

            <button
              type="button"
              onClick={() => void toggleFlag("in_watchlist")}
              className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition-colors cursor-pointer ${
                item.in_watchlist
                  ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-100"
                  : "border-white/12 bg-white/5 text-zinc-300 hover:bg-white/10"
              }`}
            >
              <Bookmark className={`h-3.5 w-3.5 ${item.in_watchlist ? "fill-current" : ""}`} />
              <span>{item.in_watchlist ? "In Watchlist" : "Add to Watchlist"}</span>
            </button>
          </div>

          {/* Launch on Active Apple TV */}
          <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Stream on {activeDevice?.name ?? "Selected Apple TV"}
              </div>
            </div>

            {orderedOffers.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {orderedOffers.map((offer) => {
                  const isPreferred = offer.provider_id === preferredProviderId;
                  return (
                    <button
                      key={`${offer.provider_id}-${offer.offer_type}`}
                      type="button"
                      onClick={() =>
                        void onLaunch({
                          providerId: offer.provider_id,
                          item,
                        })
                      }
                      className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold text-white transition-all cursor-pointer ${
                        isPreferred
                          ? "border-cyan-400/70 bg-cyan-500/20 ring-1 ring-cyan-400/40 hover:bg-cyan-500/30"
                          : "border-white/12 bg-[#161c2c] hover:border-cyan-400/60 hover:bg-cyan-500/18"
                      }`}
                    >
                      <span
                        className="h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: offer.accent_color }}
                      />
                      <span>Play via {offer.name}</span>
                      {offer.via_apple_tv_hub ? (
                        <span className="rounded bg-indigo-500/25 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-200">
                          Via Apple TV
                        </span>
                      ) : (
                        offer.deep_link_url && (
                          <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-200">
                            Direct
                          </span>
                        )
                      )}
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] uppercase text-zinc-300">
                        {offer.offer_type}
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2.5">
                <div className="w-52">
                  <SelectDropdown
                    ariaLabel="Choose provider to launch"
                    value={selectedProviderId}
                    options={launchProviderOptions}
                    onChange={setSelectedProviderId}
                  />
                </div>
                <button
                  type="button"
                  disabled={!selectedProviderId}
                  onClick={() =>
                    void onLaunch({
                      providerId: selectedProviderId,
                      item,
                    })
                  }
                  className="inline-flex items-center gap-2 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
                >
                  <Play className="h-3.5 w-3.5 fill-current" />
                  <span>Open in App</span>
                </button>
              </div>
            )}
          </div>

          {/* TV Episodes Drill-Down */}
          {item.media_type === "tv" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold text-white">Episodes</h3>
                <div className="flex items-center gap-2">
                  {launchProviderOptions.length > 0 && (
                    <div className="w-40">
                      <SelectDropdown
                        ariaLabel="Episode stream provider"
                        value={selectedProviderId}
                        options={launchProviderOptions}
                        onChange={setSelectedProviderId}
                      />
                    </div>
                  )}
                  <div className="w-36">
                    <SelectDropdown
                      ariaLabel="Select season"
                      value={String(season)}
                      options={seasonOptions}
                      onChange={(val) => setSeason(Number(val))}
                    />
                  </div>
                </div>
              </div>

              {loadingEpisodes ? (
                <div className="py-6 text-center text-xs text-zinc-400">Loading season {season}…</div>
              ) : episodes.length === 0 ? (
                <div className="rounded-xl border border-white/10 bg-white/[0.03] p-4 text-xs text-zinc-400">
                  No cached episodes yet for Season {season}. Configure a TMDB API key in Setup to load full episode lists automatically.
                </div>
              ) : (
                <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                  {episodes.map((ep) => {
                    const still = artworkUrl(ep.still_path, "w300");
                    return (
                      <div
                        key={ep.episode_number}
                        className="flex items-center justify-between gap-3 rounded-2xl border border-white/10 bg-white/[0.03] p-2.5 hover:border-white/20"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          {still && (
                            <img
                              src={still}
                              alt={ep.name}
                              className="h-14 w-24 shrink-0 rounded-xl object-cover bg-black/40"
                            />
                          )}
                          <div className="min-w-0">
                            <div className="truncate text-xs font-semibold text-white">
                              E{ep.episode_number} · {ep.name}
                            </div>
                            <div className="mt-0.5 line-clamp-2 text-[11px] text-zinc-400">
                              {ep.overview || "Episode details unavailable."}
                            </div>
                            {ep.runtime_minutes && (
                              <div className="mt-1 flex items-center gap-1 text-[10px] text-zinc-500">
                                <Clock className="h-3 w-3" /> {ep.runtime_minutes}m
                              </div>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          aria-label={`Play Episode ${ep.episode_number}`}
                          onClick={() =>
                            void onLaunch({
                              providerId: selectedProviderId,
                              item,
                              seasonNumber: ep.season_number,
                              episodeNumber: ep.episode_number,
                              subtitle: `S${ep.season_number}E${ep.episode_number} · ${ep.name}`,
                            })
                          }
                          className="shrink-0 inline-flex items-center gap-1.5 rounded-xl bg-cyan-500/20 px-3 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500 hover:text-slate-950 transition-colors cursor-pointer"
                        >
                          <Play className="h-3.5 w-3.5 fill-current" />
                          <span>Play</span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
