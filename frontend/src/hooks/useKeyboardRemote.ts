import { useEffect } from "react";

interface UseKeyboardRemoteOptions {
  enabled: boolean;
  onButton: (button: string) => void;
}

/** Binds desktop keyboard navigation keys to the active Apple TV when enabled. */
export function useKeyboardRemote({ enabled, onButton }: UseKeyboardRemoteOptions) {
  useEffect(() => {
    if (!enabled) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) {
        return;
      }

      const keyMap: Record<string, string> = {
        ArrowUp: "up",
        ArrowDown: "down",
        ArrowLeft: "left",
        ArrowRight: "right",
        Enter: "select",
        Escape: "menu",
        Backspace: "menu",
        " ": "play_pause",
        "+": "volume_up",
        "=": "volume_up",
        "-": "volume_down",
        h: "home",
      };

      const mapped = keyMap[e.key];
      if (!mapped) return;
      e.preventDefault();
      onButton(mapped);
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [enabled, onButton]);
}
