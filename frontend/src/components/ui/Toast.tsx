import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";

export interface ToastMessage {
  id: string;
  kind: "success" | "info" | "error";
  title: string;
  detail?: string;
  action?: { label: string; onClick: () => void };
}

interface ToastViewportProps {
  toasts: ToastMessage[];
  onDismiss: (id: string) => void;
}

export function ToastViewport({ toasts, onDismiss }: ToastViewportProps) {
  if (toasts.length === 0) return null;
  return (
    <div className="fixed bottom-20 right-4 z-50 flex w-full max-w-sm flex-col gap-2.5 lg:bottom-5 lg:right-[360px] xl:right-[390px]">
      {toasts.map((t) => (
        <div
          key={t.id}
          className="glass-panel flex items-start gap-3 rounded-2xl p-3.5 text-sm shadow-2xl"
        >
          {t.kind === "success" ? (
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-400" />
          ) : t.kind === "error" ? (
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          ) : (
            <Info className="mt-0.5 h-5 w-5 shrink-0 text-cyan-400" />
          )}
          <div className="min-w-0 flex-1">
            <div className="font-semibold text-white">{t.title}</div>
            {t.detail && <div className="mt-0.5 text-xs text-zinc-300">{t.detail}</div>}
            {t.action && (
              <button
                type="button"
                onClick={t.action.onClick}
                className="mt-2 inline-flex items-center rounded-lg bg-cyan-500/20 px-2.5 py-1 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/30 transition-colors cursor-pointer"
              >
                {t.action.label}
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => onDismiss(t.id)}
            aria-label="Dismiss notification"
            className="text-zinc-400 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ))}
    </div>
  );
}
