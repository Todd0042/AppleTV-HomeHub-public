import { useCallback, useEffect, useRef, useState } from "react";
import { refreshClusterPeersCache, triggerFailoverReload } from "../api/client";
import type { AppleTVDevice, DeviceStatus } from "../types";

export function useHomeHubWebSocket(
  onSnapshot: (
    devices: AppleTVDevice[],
    statuses: Record<string, DeviceStatus>,
    controllerCounts: Record<string, number>
  ) => void,
  onStatusUpdate: (status: DeviceStatus) => void
) {
  const [wsConnected, setWsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const onSnapshotRef = useRef(onSnapshot);
  const onStatusRef = useRef(onStatusUpdate);
  onSnapshotRef.current = onSnapshot;
  onStatusRef.current = onStatusUpdate;

  useEffect(() => {
    let closed = false;
    let retryTimer: number | null = null;
    let consecutiveFailures = 0;

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!closed) {
          consecutiveFailures = 0;
          setWsConnected(true);
          void refreshClusterPeersCache();
        }
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "devices_snapshot") {
            onSnapshotRef.current(
              msg.devices ?? [],
              msg.statuses ?? {},
              msg.controller_counts ?? {}
            );
          } else if (msg.type === "device_status" && msg.status) {
            onStatusRef.current(msg.status as DeviceStatus);
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = (ev) => {
        setWsConnected(false);
        wsRef.current = null;
        if (closed) return;
        consecutiveFailures += 1;
        if (ev.code === 1012 || consecutiveFailures >= 2) {
          void triggerFailoverReload();
        }
        retryTimer = window.setTimeout(connect, 2500);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      wsRef.current?.close();
    };
  }, []);

  const sendWsSwipe = useCallback((deviceId: string, dx: number, dy: number) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "swipe", device_id: deviceId, dx, dy, duration_ms: 140 }));
      return true;
    }
    return false;
  }, []);

  const sendWsSelectDevice = useCallback((deviceId: string) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "select_device", device_id: deviceId }));
      return true;
    }
    return false;
  }, []);

  return { wsConnected, sendWsSwipe, sendWsSelectDevice };
}
