import type {
  BotStatus,
  Health,
  Order,
  Position,
  ReconcileEvent,
  RunLedger,
  TokenInfo,
  TokenResponse,
} from "../types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "/api";
const TOKEN_KEY = "solanabot-jwt";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function jget<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { headers: authHeaders() });
  if (res.status === 401) {
    clearToken();
    throw new Error("Unauthorized");
  }
  if (!res.ok) throw new Error(`Request failed (${res.status})`);
  return res.json() as Promise<T>;
}

async function jpost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) {
    clearToken();
    throw new Error("Unauthorized");
  }
  if (!res.ok) throw new Error(`Request failed (${res.status})`);
  return res.json() as Promise<T>;
}

export const getHealth = () => jget<Health>("/health");
export const getBotStatus = () => jget<BotStatus>("/status");
export const getTokens = () => jget<TokenInfo[]>("/tokens");
export const getPositions = (openOnly = false) =>
  jget<Position[]>(`/positions${openOnly ? "?open_only=true" : ""}`);
export const getOrders = (limit = 50) => jget<Order[]>(`/orders?limit=${limit}`);
export const getRunLedger = (limit = 20) => jget<RunLedger[]>(`/run-ledger?limit=${limit}`);
export const getReconcileEvents = (limit = 20) =>
  jget<ReconcileEvent[]>(`/reconcile?limit=${limit}`);

export const login = (password: string) =>
  jpost<TokenResponse>("/login", { password });

export const tripKillSwitch = (reason?: string) =>
  jpost("/kill-switch", { action: "trip", reason });

export const rearmKillSwitch = () =>
  jpost("/kill-switch", { action: "rearm" });

export const manualClose = (symbol: string) =>
  jpost("/manual-close", { symbol });
