import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, keyStore, request, setUnauthorizedHandler } from "./api";
import type { Me } from "./types";

type Status = "loading" | "signed-out" | "signed-in";

interface AuthValue {
  status: Status;
  me: Me | null;
  signIn: (key: string) => Promise<void>;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queries = useQueryClient();
  const [state, setState] = useState<{ status: Status; me: Me | null }>({
    status: keyStore.get() ? "loading" : "signed-out",
    me: null,
  });

  const signOut = useCallback(() => {
    keyStore.clear();
    queries.clear();
    setState({ status: "signed-out", me: null });
  }, [queries]);

  const signIn = useCallback(async (key: string) => {
    const trimmed = key.trim();
    // Check the key before keeping it, with its own header so a bad key is never stored.
    const res = await request("/me", { key: trimmed }).catch((e: unknown) => {
      if (e instanceof ApiError && e.status === 401) {
        throw new ApiError(401, "That key was not recognised. Check it and try again.");
      }
      throw e;
    });
    keyStore.set(trimmed);
    setState({ status: "signed-in", me: (await res.json()) as Me });
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(signOut);
    return () => setUnauthorizedHandler(null);
  }, [signOut]);

  useEffect(() => {
    if (state.status !== "loading") return;
    let live = true;
    api
      .get<Me>("/me")
      .then((me) => live && setState({ status: "signed-in", me }))
      .catch(() => live && (keyStore.clear(), setState({ status: "signed-out", me: null })));
    return () => {
      live = false;
    };
  }, [state.status]);

  const value = useMemo(() => ({ ...state, signIn, signOut }), [state, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

/** The signed-in user. Only call below the sign-in gate. */
export function useMe(): Me {
  const { me } = useAuth();
  if (!me) throw new Error("useMe called while signed out");
  return me;
}
