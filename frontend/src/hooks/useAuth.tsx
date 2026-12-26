import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { api, refresh, setSignedOutHandler, type User } from "../services/api";

interface Auth {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<Auth>(null!);

export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setSignedOutHandler(() => setUser(null));
    refresh()
      .then(async (ok) => ok && setUser(await api.me()))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const value: Auth = {
    user,
    loading,
    login: async (email, password) => {
      await api.login(email, password);
      setUser(await api.me());
    },
    logout: async () => {
      await api.logout().catch(() => {});
      setUser(null);
    },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
