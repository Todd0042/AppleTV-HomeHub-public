import { useCallback, useEffect, useRef, useState } from "react";

interface UseTouchpadOptions {
  enabled: boolean;
  onSwipe: (dx: number, dy: number) => void;
  onTapSelect: () => void;
}

/**
 * Maps laptop trackpads (2-finger wheel gestures + optional Pointer-Lock clickpad)
 * and mobile touch gestures into Apple TV swipes & clicks while cleanly staying out
 * of the way on desktops with no trackpad.
 */
export function useTouchpad({ enabled, onSwipe, onTapSelect }: UseTouchpadOptions) {
  const surfaceRef = useRef<HTMLDivElement | null>(null);
  const [hasTouchpadOrTouch, setHasTouchpadOrTouch] = useState<boolean>(false);
  const [pointerLocked, setPointerLocked] = useState(false);
  const [gestureDirection, setGestureDirection] = useState<string | null>(null);

  const wheelAccumRef = useRef({ dx: 0, dy: 0, lastFiredAt: 0 });
  const touchStartRef = useRef<{ x: number; y: number; time: number } | null>(null);
  const lockAccumRef = useRef({ dx: 0, dy: 0, lastFiredAt: 0, moved: false });

  useEffect(() => {
    const coarse = window.matchMedia("(pointer: coarse)").matches;
    const anyTouch = navigator.maxTouchPoints > 0;
    const onLaptop = /laptop|book|thinkpad|mac/i.test(navigator.userAgent) || coarse || anyTouch;
    setHasTouchpadOrTouch(onLaptop);

    // If the user ever performs horizontal or fine wheel scrolling anywhere on the surface,
    // mark touchpad capability dynamically (and cleanly remain silent on desktop mouse-only setups).
    const detectPrecisionWheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaX) > 0 || (e.deltaMode === 0 && Math.abs(e.deltaY) < 40)) {
        setHasTouchpadOrTouch(true);
      }
    };
    window.addEventListener("wheel", detectPrecisionWheel, { passive: true, once: true });
    return () => window.removeEventListener("wheel", detectPrecisionWheel);
  }, []);

  useEffect(() => {
    const onLockChange = () => {
      const locked = document.pointerLockElement === surfaceRef.current;
      setPointerLocked(locked);
    };
    document.addEventListener("pointerlockchange", onLockChange);
    return () => document.removeEventListener("pointerlockchange", onLockChange);
  }, []);

  const flashDirection = useCallback((dir: string) => {
    setGestureDirection(dir);
    window.setTimeout(() => setGestureDirection((prev) => (prev === dir ? null : prev)), 260);
  }, []);

  const emitDirectionalSwipe = useCallback(
    (dx: number, dy: number) => {
      if (Math.abs(dx) >= Math.abs(dy)) {
        const sign = dx > 0 ? 1 : -1;
        onSwipe(sign * 0.85, 0);
        flashDirection(sign > 0 ? "right" : "left");
      } else {
        const sign = dy > 0 ? 1 : -1;
        onSwipe(0, sign * 0.85);
        flashDirection(sign > 0 ? "down" : "up");
      }
    },
    [flashDirection, onSwipe]
  );

  // Laptop 2-finger trackpad scroll -> swipe
  const onWheel = useCallback(
    (e: React.WheelEvent<HTMLDivElement>) => {
      if (!enabled) return;
      e.preventDefault();
      setHasTouchpadOrTouch(true);
      const now = performance.now();
      const acc = wheelAccumRef.current;
      if (now - acc.lastFiredAt < 170) return;

      acc.dx += e.deltaX;
      acc.dy += e.deltaY;
      const threshold = 48;
      if (Math.hypot(acc.dx, acc.dy) >= threshold) {
        emitDirectionalSwipe(acc.dx, acc.dy);
        acc.dx = 0;
        acc.dy = 0;
        acc.lastFiredAt = now;
      }
    },
    [emitDirectionalSwipe, enabled]
  );

  // Mobile touchscreen 1-finger swipe + tap
  const onTouchStart = useCallback((e: React.TouchEvent<HTMLDivElement>) => {
    if (!enabled || e.touches.length === 0) return;
    const t = e.touches[0];
    touchStartRef.current = { x: t.clientX, y: t.clientY, time: performance.now() };
  }, [enabled]);

  const onTouchEnd = useCallback(
    (e: React.TouchEvent<HTMLDivElement>) => {
      if (!enabled || !touchStartRef.current || e.changedTouches.length === 0) return;
      const t = e.changedTouches[0];
      const dx = t.clientX - touchStartRef.current.x;
      const dy = t.clientY - touchStartRef.current.y;
      const elapsed = performance.now() - touchStartRef.current.time;
      touchStartRef.current = null;

      if (Math.hypot(dx, dy) < 16 && elapsed < 300) {
        onTapSelect();
        flashDirection("select");
      } else if (Math.hypot(dx, dy) >= 24) {
        emitDirectionalSwipe(dx, dy);
      }
    },
    [emitDirectionalSwipe, enabled, flashDirection, onTapSelect]
  );

  // Pointer-Lock 1-finger laptop clickpad gliding
  const onPointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!enabled || !pointerLocked) return;
      const now = performance.now();
      const acc = lockAccumRef.current;
      acc.dx += e.movementX;
      acc.dy += e.movementY;
      if (Math.hypot(acc.dx, acc.dy) > 4) acc.moved = true;
      if (now - acc.lastFiredAt < 150) return;
      if (Math.hypot(acc.dx, acc.dy) >= 42) {
        emitDirectionalSwipe(acc.dx, acc.dy);
        acc.dx = 0;
        acc.dy = 0;
        acc.lastFiredAt = now;
      }
    },
    [emitDirectionalSwipe, enabled, pointerLocked]
  );

  const onClickSurface = useCallback(() => {
    if (!enabled) return;
    if (pointerLocked) {
      if (!lockAccumRef.current.moved) {
        onTapSelect();
        flashDirection("select");
      }
      lockAccumRef.current.moved = false;
      return;
    }
    if (hasTouchpadOrTouch && !window.matchMedia("(pointer: coarse)").matches) {
      surfaceRef.current?.requestPointerLock?.();
    } else {
      onTapSelect();
      flashDirection("select");
    }
  }, [enabled, flashDirection, hasTouchpadOrTouch, onTapSelect, pointerLocked]);

  const toggleClickpadLock = useCallback(() => {
    if (pointerLocked) {
      document.exitPointerLock?.();
    } else {
      surfaceRef.current?.requestPointerLock?.();
    }
  }, [pointerLocked]);

  return {
    surfaceRef,
    hasTouchpadOrTouch,
    pointerLocked,
    gestureDirection,
    toggleClickpadLock,
    handlers: {
      onWheel,
      onTouchStart,
      onTouchEnd,
      onPointerMove,
      onClick: onClickSurface,
    },
  };
}
