import { AlertTriangle, Download, RefreshCw, Tv } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { MissingAppConflict, ProviderSummary } from "../types";
import { Modal } from "./ui/Modal";

interface MissingAppModalProps {
  conflict: MissingAppConflict | null;
  providerSummary: ProviderSummary | undefined;
  onClose: () => void;
  onRescannedAndRetry: () => Promise<void>;
  onSwitchDeviceAndRetry: (deviceId: string) => Promise<void>;
  onNotify: (kind: "success" | "info" | "error", title: string, detail?: string) => void;
}

export function MissingAppModal({
  conflict,
  providerSummary,
  onClose,
  onRescannedAndRetry,
  onSwitchDeviceAndRetry,
  onNotify,
}: MissingAppModalProps) {
  const [openingStore, setOpeningStore] = useState(false);
  const [rescanning, setRescanning] = useState(false);

  if (!conflict) return null;

  const handleOpenStore = async () => {
    setOpeningStore(true);
    try {
      await api.openAppStore(conflict.device_id, conflict.provider_id);
      onNotify(
        "info",
        `Opened App Store on ${conflict.device_name}`,
        `Install and sign into ${conflict.provider_name}, then click Re-scan Apps.`
      );
    } catch (err) {
      onNotify("error", "Could not open App Store", err instanceof Error ? err.message : String(err));
    } finally {
      setOpeningStore(false);
    }
  };

  const handleRescan = async () => {
    setRescanning(true);
    try {
      await api.rescanDeviceApps(conflict.device_id);
      await onRescannedAndRetry();
    } catch (err) {
      onNotify("error", "App re-scan failed", err instanceof Error ? err.message : String(err));
    } finally {
      setRescanning(false);
    }
  };

  const availableElsewhere = providerSummary?.installed_on.filter((d) => d.id !== conflict.device_id) ?? [];

  return (
    <Modal
      open={Boolean(conflict)}
      title={`${conflict.provider_name} Isn't Installed on ${conflict.device_name}`}
      subtitle="Setup reminder before streaming"
      onClose={onClose}
      maxWidthClass="max-w-lg"
      keepRemoteVisible
    >
      <div className="space-y-5">
        <div className="flex items-start gap-3 rounded-2xl border border-amber-400/30 bg-amber-500/12 p-4">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-300" />
          <div className="text-sm text-amber-100">
            <p className="font-semibold">
              Install &amp; Sign Into {conflict.provider_name} on {conflict.device_name}
            </p>
            <p className="mt-1 text-xs leading-relaxed text-amber-200/85">
              Another Apple TV in your house has {conflict.provider_name}, so this title appears in search—but{" "}
              <strong>{conflict.device_name}</strong> doesn&apos;t have the app installed yet.
            </p>
          </div>
        </div>

        <div className="flex flex-col gap-2.5 sm:flex-row">
          <button
            type="button"
            disabled={openingStore}
            onClick={() => void handleOpenStore()}
            className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-cyan-500 px-4 py-2.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50 cursor-pointer"
          >
            <Download className="h-4 w-4" />
            <span>{openingStore ? "Opening App Store…" : `Open App Store on ${conflict.device_name}`}</span>
          </button>

          <button
            type="button"
            disabled={rescanning}
            onClick={() => void handleRescan()}
            className="flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/8 px-4 py-2.5 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`h-4 w-4 ${rescanning ? "animate-spin" : ""}`} />
            <span>{rescanning ? "Re-scanning…" : "Re-scan & Retry"}</span>
          </button>
        </div>

        {availableElsewhere.length > 0 && (
          <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
            <div className="text-xs font-semibold text-zinc-300">
              Already installed on these household Apple TVs:
            </div>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {availableElsewhere.map((dev) => (
                <button
                  key={dev.id}
                  type="button"
                  onClick={() => void onSwitchDeviceAndRetry(dev.id)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/25 cursor-pointer"
                >
                  <Tv className="h-3.5 w-3.5" />
                  <span>Play on {dev.name}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
