import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');
const ACCESS_TOKEN_STORAGE_KEY = 'csl_access_token';

function readStoredAccessToken(): string | null {
  try {
    return typeof window !== 'undefined' ? window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY) : null;
  } catch {
    return null;
  }
}

function writeStoredAccessToken(token: string | null) {
  try {
    if (typeof window === 'undefined') return;
    if (token) {
      window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

let accessToken: string | null = readStoredAccessToken();
let refreshPromise: Promise<string | null> | null = null;
let onSessionExpiredCallback: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
  writeStoredAccessToken(token);
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function registerSessionExpiredHandler(cb: () => void) {
  onSessionExpiredCallback = cb;
}

export const DEFAULT_API_TIMEOUT_MS = 20_000;
export const IMPORT_REQUEST_TIMEOUT_MS = Number(import.meta.env.VITE_IMPORT_TIMEOUT_MS) || 120_000;

export const api = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  timeout: DEFAULT_API_TIMEOUT_MS,
});

export function isRequestTimeoutError(err: unknown): boolean {
  if (!axios.isAxiosError(err)) return false;
  return err.code === 'ECONNABORTED' || (err.message || '').toLowerCase().includes('timeout');
}

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessToken && config.headers) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

const AUTH_BYPASS_PATHS = ['/auth/login/', '/auth/refresh/', '/auth/setup-password/', '/auth/password-reset/'];

export async function refreshAccessToken(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = axios
      .post<{ access: string }>(`${API_BASE_URL}/auth/refresh/`, {}, { withCredentials: true, timeout: 10000 })
      .then((res) => {
        setAccessToken(res.data.access);
        return accessToken;
      })
      .catch(() => {
        setAccessToken(null);
        return null;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const originalRequest = error.config as (InternalAxiosRequestConfig & { _retry?: boolean }) | undefined;
    const url = originalRequest?.url || '';
    const isAuthBypass = AUTH_BYPASS_PATHS.some((p) => url.includes(p));

    if (error.response?.status === 401 && originalRequest && !originalRequest._retry && !isAuthBypass) {
      originalRequest._retry = true;
      const newToken = await refreshAccessToken();
      if (newToken) {
        if (originalRequest.headers) {
          originalRequest.headers.Authorization = `Bearer ${newToken}`;
        }
        return api(originalRequest);
      }
      onSessionExpiredCallback?.();
    }
    return Promise.reject(error);
  }
);

export function extractApiError(err: unknown, fallback = 'An unexpected error occurred.'): string {
  if (isRequestTimeoutError(err)) {
    return 'The request timed out while waiting for the server. Please check the current status before retrying.';
  }
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as
      | { error?: { message?: string }; detail?: string; message?: string }
      | undefined;
    if (data?.error?.message) return data.error.message;
    if (typeof data?.detail === 'string') return data.detail;
    if (typeof data?.message === 'string') return data.message;
    if (err.message) return err.message;
  }
  if (err instanceof Error) return err.message;
  return fallback;
}
