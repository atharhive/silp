import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { Button, Field, Input } from "@/design";
import { useAuth } from "@/lib/auth";
import { request } from "@/lib/api";

export function Login() {
  const { status, signIn } = useAuth();
  const location = useLocation();
  const [tab, setTab] = useState<"signin" | "register">("signin");

  // sign-in state
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();

  // register state
  const [regName, setRegName] = useState("");
  const [regRole, setRegRole] = useState("project_manager");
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
      const res = await request("/api/v1/register", {
        method: "POST",
        key: null, // no auth needed
        body: JSON.stringify({ name: regName, role: regRole }),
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
    <main className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-2">
          <span aria-hidden className="size-2 bg-accent" />
          <span className="text-lg font-medium text-fg">Silp</span>
        </div>

        {/* tabs */}
        <div className="flex gap-4 mb-5 border-b border-line">
          {(["signin", "register"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`pb-2 text-sm font-medium transition-colors ${
                tab === t
                  ? "border-b-2 border-accent text-fg"
                  : "text-fg-2 hover:text-fg"
              }`}
            >
              {t === "signin" ? "Sign in" : "Register"}
            </button>
          ))}
        </div>

        {tab === "signin" && (
          <>
            <p className="mb-5 text-sm text-fg-2">
              Enter your API key to sign in.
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
            <p className="mt-4 text-xs text-fg-3">
              No key yet?{" "}
              <button onClick={() => setTab("register")} className="text-accent underline">
                Register here
              </button>
            </p>
          </>
        )}

        {tab === "register" && (
          <>
            <p className="mb-5 text-sm text-fg-2">
              Create your account. Your API key is generated instantly.
            </p>

            {newKey ? (
              <div className="space-y-4">
                <div className="rounded border border-line bg-surface-2 p-3">
                  <p className="text-xs text-fg-2 mb-1">Your API key — save it now:</p>
                  <p className="font-mono text-xs text-fg break-all select-all">{newKey}</p>
                </div>
                <Button variant="primary" className="w-full" onClick={useNewKey} loading={busy}>
                  Continue to Silp →
                </Button>
                <p className="text-xs text-fg-3 text-center">
                  Also share this key with teammates via Telegram by sending<br/>
                  <span className="num">/start</span> your key to @silp_ai_bot is not needed — just sign in above.
                </p>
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
                <Field label="Role">
                  {(props) => (
                    <select
                      {...props}
                      value={regRole}
                      onChange={(e) => setRegRole(e.target.value)}
                      className="w-full rounded border border-line bg-surface px-3 py-2 text-sm text-fg"
                    >
                      <option value="project_manager">Project Manager</option>
                      <option value="finance">Finance / Accounts</option>
                      <option value="viewer">Viewer (read-only)</option>
                    </select>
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
    </main>
  );
}
