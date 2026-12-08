import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, getAccessToken, refreshAccessToken, registerSessionExpiredHandler, setAccessToken } from '../api/client';
import type { AuthUser } from '../types';

export type LoginCredentials =
  | { login_type: 'STUDENT'; registration_number: string; password: string }
  | { login_type?: 'STAFF'; email: string; password: string };

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (credentialsOrEmail: string | LoginCredentials, password?: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<AuthUser | null>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const queryClient = useQueryClient();

  const clearSession = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    registerSessionExpiredHandler(clearSession);
  }, [clearSession]);

  const refreshUser = useCallback(async (): Promise<AuthUser | null> => {
    try {
      const res = await api.get<AuthUser>('/auth/me/');
      setUser(res.data);
      return res.data;
    } catch {
      clearSession();
      return null;
    }
  }, [clearSession]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const existingToken = getAccessToken();
        if (existingToken) {
          await refreshUser();
          return;
        }
        const token = await refreshAccessToken();
        if (!active) return;
        if (token) {
          await refreshUser();
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [refreshUser]);

  const login = useCallback(
    async (credentialsOrEmail: string | LoginCredentials, password?: string): Promise<AuthUser> => {
      const payload =
        typeof credentialsOrEmail === 'string'
          ? { login_type: 'STAFF' as const, email: credentialsOrEmail, password: password || '' }
          : credentialsOrEmail;
      const res = await api.post<{ access: string; user: AuthUser }>('/auth/login/', payload);
      setAccessToken(res.data.access);
      setUser(res.data.user);
      queryClient.clear();
      return res.data.user;
    },
    [queryClient]
  );

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout/');
    } finally {
      clearSession();
    }
  }, [clearSession]);

  return (
    <AuthContext.Provider value={{ user, loading, login, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
