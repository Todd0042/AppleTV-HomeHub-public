import { KeyRound } from "lucide-react";
import { useState } from "react";
import type { PairingSession } from "../types";
import { Modal } from "./ui/Modal";

interface PairingModalProps {
  session: PairingSession | null;
  onSubmitPin: (pin: string) => Promise<void>;
  onCancel: () => Promise<void>;
}

export function PairingModal({ session, onSubmitPin, onCancel }: PairingModalProps) {
  const [pin, setPin] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!session) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pin.trim().length < 4) {
      setError("Enter the 4-digit PIN displayed on your TV screen.");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await onSubmitPin(pin.trim());
      setPin("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Pairing failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={Boolean(session)}
      title={`Pair ${session.device_name}`}
      subtitle={`Protocol: ${session.protocol}`}
      onClose={() => void onCancel()}
      maxWidthClass="max-w-md"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="flex items-start gap-3 rounded-2xl border border-cyan-400/25 bg-cyan-500/10 p-4 text-xs text-cyan-100">
          <KeyRound className="mt-0.5 h-5 w-5 shrink-0 text-cyan-300" />
          <div>
            Look at your TV screen connected to <strong>{session.device_name}</strong> and enter the 4-digit PIN shown.
          </div>
        </div>

        <div>
          <label className="block text-xs font-semibold text-zinc-300 mb-1.5">
            4-Digit Apple TV PIN
          </label>
          <input
            type="text"
            inputMode="numeric"
            autoFocus
            maxLength={8}
            value={pin}
            onChange={(e) => setPin(e.target.value)}
            placeholder="e.g. 1234"
            className="w-full rounded-xl border border-white/15 bg-black/40 px-4 py-3 text-center text-2xl font-bold tracking-[0.5em] text-white placeholder:text-sm placeholder:tracking-normal placeholder:font-normal placeholder:text-zinc-500 focus:border-cyan-400 focus:outline-none"
          />
        </div>

        {error && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => void onCancel()}
            className="rounded-xl border border-white/12 bg-white/5 px-4 py-2 text-xs font-semibold text-zinc-300 hover:bg-white/10 cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-xl bg-cyan-500 px-5 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50 cursor-pointer"
          >
            {submitting ? "Verifying…" : "Complete Pairing"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
