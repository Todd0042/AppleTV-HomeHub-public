import { Check, ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

export interface SelectOption {
  value: string;
  label: string;
  sublabel?: string;
  dotColor?: string;
  badge?: string;
  group?: string;
  disabled?: boolean;
}

interface SelectDropdownProps {
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  ariaLabel: string;
  className?: string;
  menuClassName?: string;
  footerAction?: { label: string; onClick: () => void };
}

/**
 * 100% custom dark-themed accessible dropdown popover (zero native OS <select>).
 */
export function SelectDropdown({
  value,
  options,
  onChange,
  placeholder = "Select...",
  ariaLabel,
  className = "",
  menuClassName = "",
  footerAction,
}: SelectDropdownProps) {
  const [open, setOpen] = useState(false);
  const [highlightedIdx, setHighlightedIdx] = useState(-1);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const listboxId = useId();

  const selected = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onEscape);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onEscape);
    };
  }, [open]);

  const handleToggle = () => {
    setOpen((prev) => {
      const next = !prev;
      if (next) {
        const idx = options.findIndex((o) => o.value === value);
        setHighlightedIdx(idx >= 0 ? idx : 0);
      }
      return next;
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (!open) {
      if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") {
        e.preventDefault();
        handleToggle();
      }
      return;
    }

    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlightedIdx((prev) => Math.min(options.length - 1, prev + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlightedIdx((prev) => Math.max(0, prev - 1));
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      const opt = options[highlightedIdx];
      if (opt && !opt.disabled) {
        onChange(opt.value);
        setOpen(false);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
    }
  };

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        onClick={handleToggle}
        onKeyDown={handleKeyDown}
        className={`group flex w-full items-center justify-between gap-2.5 rounded-xl border px-3.5 py-2 text-left text-sm transition-all cursor-pointer ${
          open
            ? "border-cyan-400/60 bg-[#171d2c] ring-2 ring-cyan-500/20 text-white"
            : "border-white/12 bg-[#121723]/95 hover:border-white/25 hover:bg-[#171d2b] text-zinc-100"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2.5">
          {selected?.dotColor && (
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full ring-2 ring-white/10"
              style={{ backgroundColor: selected.dotColor }}
            />
          )}
          <span className="truncate font-medium">
            {selected ? selected.label : placeholder}
          </span>
          {selected?.badge && (
            <span className="hidden sm:inline-flex shrink-0 rounded-md bg-white/8 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-zinc-300">
              {selected.badge}
            </span>
          )}
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-zinc-400 transition-transform duration-150 ${
            open ? "rotate-180 text-cyan-300" : "group-hover:text-zinc-200"
          }`}
        />
      </button>

      {open && (
        <div
          id={listboxId}
          role="listbox"
          aria-label={ariaLabel}
          className={`absolute left-0 right-0 z-50 mt-2 overflow-hidden rounded-2xl border border-white/15 bg-[#111623]/98 shadow-2xl shadow-black/70 backdrop-blur-xl ${menuClassName}`}
        >
          <div className="max-h-72 overflow-y-auto p-1.5">
            {options.length === 0 ? (
              <div className="px-3 py-3 text-xs text-zinc-400">No options available</div>
            ) : (
              options.map((opt, index) => {
                const isSelected = opt.value === value;
                const isHighlighted = index === highlightedIdx;
                const showGroupHeader =
                  opt.group && (index === 0 || options[index - 1]?.group !== opt.group);
                return (
                  <div key={opt.value}>
                    {showGroupHeader && (
                      <div className="px-3 pt-2 pb-1 text-[10px] font-bold uppercase tracking-wider text-zinc-400">
                        {opt.group}
                      </div>
                    )}
                    <button
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      disabled={opt.disabled}
                      onMouseEnter={() => setHighlightedIdx(index)}
                      onClick={() => {
                        if (opt.disabled) return;
                        onChange(opt.value);
                        setOpen(false);
                      }}
                      className={`flex w-full items-center justify-between gap-2.5 rounded-xl px-3 py-2.5 text-left transition-colors cursor-pointer ${
                        opt.disabled
                          ? "opacity-45 cursor-not-allowed"
                          : isSelected
                          ? "bg-cyan-500/18 text-cyan-100"
                          : isHighlighted
                          ? "bg-white/8 text-white"
                          : "text-zinc-200 hover:bg-white/6"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {opt.dotColor && (
                          <span
                            className="h-2.5 w-2.5 shrink-0 rounded-full ring-2 ring-white/10"
                            style={{ backgroundColor: opt.dotColor }}
                          />
                        )}
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium">{opt.label}</div>
                          {opt.sublabel && (
                            <div className="truncate text-xs text-zinc-400">{opt.sublabel}</div>
                          )}
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        {opt.badge && (
                          <span
                            aria-hidden="true"
                            className="rounded-md bg-white/8 px-1.5 py-0.5 text-[10px] font-medium text-zinc-300"
                          >
                            {opt.badge}
                          </span>
                        )}
                        {isSelected && <Check className="h-4 w-4 text-cyan-300" />}
                      </div>
                    </button>
                  </div>
                );
              })
            )}
          </div>
          {footerAction && (
            <div className="border-t border-white/10 bg-black/25 p-1.5">
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  footerAction.onClick();
                }}
                className="flex w-full items-center justify-center rounded-xl px-3 py-2 text-xs font-semibold text-cyan-300 hover:bg-cyan-500/15 transition-colors cursor-pointer"
              >
                {footerAction.label}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
