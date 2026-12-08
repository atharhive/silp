import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { Button, Field, Input } from "@/design";
import { useAuth } from "@/lib/auth";
import { request } from "@/lib/api";

export function Login() {
  const { status, signIn } = useAuth();
  const location = useLocation();
  const [tab, setTab] = useState<"signin" | "register">("signin");
  // Register is shown only when the server has public demo registration switched on.
  const [canRegister, setCanRegister] = useState(false);
  useEffect(() => {
    request("/register", { key: null })
      .then((r) => (r.ok ? r.json() : { enabled: false }))
      .then((b: { enabled?: boolean }) => setCanRegister(b.enabled === true))
      .catch(() => setCanRegister(false));
  }, []);

  // sign-in state
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();

  // register state
  const [regName, setRegName] = useState("");
  const [regBusy, setRegBusy] = useState(false);
  const [regError, setRegError] = useState<string | undefined>();
  const [newKey, setNewKey] = useState<string | undefined>();

  if (status === "signed-in") {
    const from = (location.state as { from?: string } | null)?.from ?? "/";
    return <Navigate to={from} replace />;
  }

  const submitSignIn = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await signIn(key);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in");
    } finally {
      setBusy(false);
    }
  };

  const submitRegister = async (e: FormEvent) => {
    e.preventDefault();
    setRegBusy(true);
    setRegError(undefined);
    setNewKey(undefined);
    try {
      const res = await request("/register", {
        method: "POST",
        key: null, // no auth needed
        body: JSON.stringify({ name: regName }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail ?? `Error ${res.status}`);
      }
      const data = await res.json();
      setNewKey(data.api_key);
    } catch (err) {
      setRegError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setRegBusy(false);
    }
  };

  const useNewKey = async () => {
    if (newKey) {
      setBusy(true);
      try { await signIn(newKey); } finally { setBusy(false); }
    }
  };

  return (
    <main className="grid min-h-screen place-items-center bg-bg px-4 py-10">
      <div className="w-full max-w-md">
        <a href="/" className="mb-8 flex items-center gap-2 text-fg no-underline">
          <span aria-hidden className="size-3 bg-accent" />
          <span className="text-xl font-semibold tracking-tight">Silp</span>
        </a>

        <div className="overflow-hidden rounded-md border border-line bg-surface shadow-pop">
          <div aria-hidden className="h-1.5 bg-accent" />
          <div className="p-7">
            <h1 className="text-2xl font-semibold text-fg">
              {tab === "signin" ? "Sign in" : "Create a viewer account"}
            </h1>

            {canRegister && (
              <div role="tablist" className="mt-5 flex gap-5 border-b border-line">
                {(["signin", "register"] as const).map((t) => (
                  <button
                    key={t}
                    role="tab"
                    aria-selected={tab === t}
                    onClick={() => setTab(t)}
                    className={`-mb-px pb-2 text-sm font-medium transition-colors ${
                      tab === t ? "border-b-2 border-accent text-fg" : "text-fg-2 hover:text-fg"
                    }`}
                  >
                    {t === "signin" ? "API key" : "Register"}
                  </button>
                ))}
              </div>
            )}

            {tab === "signin" && (
              <>
                <p className="mb-6 mt-3 text-sm text-fg-2">
                  Paste the API key your admin gave you. It starts with <span className="num text-fg">silp_</span>.
                </p>
                <form onSubmit={submitSignIn} className="space-y-4">
                  <Field label="API key" error={error}>
                    {(props) => (
                      <Input
                        {...props}
                        type="password"
                        autoComplete="off"
                        spellCheck={false}
                        autoFocus
                        value={key}
                        onChange={(e) => setKey(e.target.value)}
                        placeholder="silp_…"
                        className="num"
                      />
                    )}
                  </Field>
                  <Button type="submit" variant="primary" loading={busy} disabled={!key.trim()} className="w-full">
                    Sign in
                  </Button>
                </form>
                <p className="mt-5 text-xs text-fg-3">
                  {canRegister ? (
                    <>
                      No key yet?{" "}
                      <button onClick={() => setTab("register")} className="text-accent-text underline">
                        Create a read-only account
                      </button>
                    </>
                  ) : (
                    "No key yet? Ask your Silp admin. Keys are created on the Team page."
                  )}
                </p>
              </>
            )}

            {tab === "register" && canRegister && (
              <>
                <p className="mb-6 mt-3 text-sm text-fg-2">
                  You get a read-only key straight away. An admin can give you a bigger role later.
                </p>
                {newKey ? (
                  <div className="space-y-4">
                    <div className="rounded-md border border-line bg-surface-2 p-3">
                      <p className="mb-1 text-xs text-fg-2">Your API key. Save it now, it is shown once:</p>
                      <p className="break-all font-mono text-xs text-fg select-all">{newKey}</p>
                    </div>
                    <Button variant="primary" className="w-full" onClick={useNewKey} loading={busy}>
                      Continue to Silp
                    </Button>
                  </div>
                ) : (
                  <form onSubmit={submitRegister} className="space-y-4">
                    <Field label="Your name" error={regError}>
                      {(props) => (
                        <Input
                          {...props}
                          autoFocus
                          value={regName}
                          onChange={(e) => setRegName(e.target.value)}
                          placeholder="e.g. Ravi Kumar"
                        />
                      )}
                    </Field>
                    <Button type="submit" variant="primary" loading={regBusy} disabled={!regName.trim()} className="w-full">
                      Create account
                    </Button>
                  </form>
                )}
              </>
            )}
          </div>
        </div>

        <p className="mt-6 text-center text-xs text-fg-3">
          Procurement for construction sites. <a href="/" className="underline">About Silp</a>
        </p>
      </div>
    </main>
  );
}
