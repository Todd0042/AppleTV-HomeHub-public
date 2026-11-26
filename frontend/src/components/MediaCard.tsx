import { Bookmark, Film, Play, Star } from "lucide-react";
import { artworkUrl } from "../api/client";
import type { MediaItem } from "../types";

interface MediaCardProps {
  item: MediaItem;
  onSelect: (item: MediaItem) => void;
}

export function MediaCard({ item, onSelect }: MediaCardProps) {
  const poster = artworkUrl(item.poster_path, "w342");

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      className="group relative flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#121723] text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-cyan-400/45 hover:shadow-xl hover:shadow-cyan-950/30 cursor-pointer"
    >
      <div className="relative aspect-[2/3] w-full overflow-hidden bg-[#171d2c]">
        {poster ? (
          <img
            src={poster}
            alt={item.title}
            loading="lazy"
            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-4 text-center text-zinc-500">
            <Film className="h-8 w-8 opacity-40" />
            <span className="line-clamp-3 text-xs font-medium text-zinc-400">{item.title}</span>
          </div>
        )}

        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/85 via-black/15 to-transparent opacity-80" />

        {/* Top badges */}
        <div className="absolute left-2 right-2 top-2 flex items-center justify-between gap-1">
          {item.rating > 0 ? (
            <span className="inline-flex items-center gap-1 rounded-lg bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-amber-300 backdrop-blur-sm">
              <Star className="h-3 w-3 fill-amber-400 text-amber-400" />
              {item.rating.toFixed(1)}
            </span>
          ) : (
            <span />
          )}
          <div className="flex items-center gap-1">
            {item.owned_apple_library && (
              <span className="rounded-lg bg-white/90 px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
                OWNED
              </span>
            )}
            {item.in_watchlist && (
              <span className="rounded-lg bg-cyan-500/85 p-1 text-slate-950">
                <Bookmark className="h-3 w-3 fill-current" />
              </span>
            )}
          </div>
        </div>

        {/* Hover play pill */}
        <div className="absolute inset-0 flex items-center justify-center opacity-0 transition-opacity group-hover:opacity-100">
          <span className="flex h-11 w-11 items-center justify-center rounded-full bg-cyan-400 text-slate-950 shadow-xl">
            <Play className="h-5 w-5 fill-current ml-0.5" />
          </span>
        </div>

        {/* Bottom provider chips */}
        {item.providers.length > 0 && (
          <div className="absolute bottom-2 left-2 right-2 flex flex-wrap gap-1">
            {item.providers.slice(0, 3).map((offer) => (
              <span
                key={`${offer.provider_id}-${offer.offer_type}`}
                className="rounded-md px-1.5 py-0.5 text-[10px] font-bold text-white shadow"
                style={{ backgroundColor: `${offer.accent_color}dd` }}
              >
                {offer.short_label}
              </span>
            ))}
            {item.providers.length > 3 && (
              <span className="rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-200">
                +{item.providers.length - 3}
              </span>
            )}
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col justify-between p-3">
        <div className="line-clamp-2 text-xs font-semibold leading-snug text-zinc-100 group-hover:text-cyan-200">
          {item.title}
        </div>
        <div className="mt-1.5 flex items-center justify-between gap-1.5 text-[11px] text-zinc-400">
          <span>{item.release_year ?? "—"}</span>
          <div className="flex items-center gap-1.5">
            {item.content_rating && (
              <span className="rounded border border-white/15 bg-white/6 px-1.5 py-0.2 text-[10px] font-semibold text-zinc-200">
                {item.content_rating}
              </span>
            )}
            <span className="uppercase">{item.media_type === "tv" ? "Series" : "Movie"}</span>
          </div>
        </div>
      </div>
    </button>
  );
}
