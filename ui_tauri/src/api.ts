/** Cliente HTTP + SSE 100% local (127.0.0.1) hacia `jarvis/core/api_server.py`. */

import { invoke } from "@tauri-apps/api/core";

export interface BackendConfig {
  url: string;
  token: string;
}

let cachedCfg: BackendConfig | null = null;

export async function getBackend(): Promise<BackendConfig> {
  if (cachedCfg) return cachedCfg;
  try {
    cachedCfg = await invoke<BackendConfig>("get_backend_config");
  } catch {
    const params = new URLSearchParams(window.location.search);
    cachedCfg = {
      url: params.get("api") || "http://127.0.0.1:8765",
      token: params.get("token") || "",
    };
  }
  return cachedCfg;
}

export async function apiGet<T = any>(path: string): Promise<T> {
  const cfg = await getBackend();
  const res = await fetch(`${cfg.url}${path}`, {
    headers: cfg.token ? { Authorization: `Bearer ${cfg.token}` } : {},
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  return res.json();
}

export async function apiPost<T = any>(path: string, body: Record<string, any> = {}): Promise<T> {
  const cfg = await getBackend();
  const res = await fetch(`${cfg.url}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(cfg.token ? { Authorization: `Bearer ${cfg.token}` } : {}),
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  return res.json();
}

export async function logoUrl(cacheBust = ""): Promise<string> {
  const cfg = await getBackend();
  const qs = new URLSearchParams();
  if (cfg.token) qs.set("key", cfg.token);
  if (cacheBust) qs.set("v", cacheBust);
  return `${cfg.url}/api/studio/logo.png?${qs.toString()}`;
}

export function subscribeEvents(handlers: Record<string, (data: any) => void>): () => void {
  let closed = false;
  let ctrl: AbortController | null = null;

  (async () => {
    const cfg = await getBackend();
    while (!closed) {
      ctrl = new AbortController();
      try {
        const res = await fetch(`${cfg.url}/api/studio/events`, {
          headers: cfg.token ? { Authorization: `Bearer ${cfg.token}` } : {},
          signal: ctrl.signal,
        });
        if (!res.ok || !res.body) throw new Error(`SSE HTTP ${res.status}`);
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        while (!closed) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const blocks = buf.split("\n\n");
          buf = blocks.pop() || "";
          for (const blk of blocks) {
            if (!blk || blk.startsWith(":")) continue;
            let ev = "message", data = "";
            for (const line of blk.split("\n")) {
              if (line.startsWith("event:")) ev = line.slice(6).trim();
              else if (line.startsWith("data:")) data += line.slice(5).trim();
            }
            if (data && handlers[ev]) {
              try { handlers[ev](JSON.parse(data)); } catch { /* ignore */ }
            }
          }
        }
      } catch {
        if (!closed) await new Promise(r => setTimeout(r, 1500));
      }
    }
  })();

  return () => {
    closed = true;
    try { ctrl?.abort(); } catch { /* ignore */ }
  };
}
