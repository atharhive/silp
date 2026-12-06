import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { Button, Field, Input } from "@/design";
import { useAuth } from "@/lib/auth";

export function Login() {
  const { status, signIn } = useAuth();
  const location = useLocation();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();

  if (status === "signed-in") {
    const from = (location.state as { from?: string } | null)?.from ?? "/";
    return <Navigate to={from} replace />;
  }

  const submit = async (e: FormEvent) => {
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

  return (
    <main className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-2">
          <span aria-hidden className="size-2 rounded-full bg-accent" />
          <span className="text-lg font-medium text-fg">Silp</span>
        </div>
        <h1 className="text-xl text-fg">Sign in</h1>
        <p className="mt-1 mb-5 text-sm text-fg-2">
          Use the API key an admin gave you. It is kept for this browser tab only.
        </p>
        <form onSubmit={submit} className="space-y-4">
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
        <p className="mt-6 text-xs text-fg-3">
          No key yet? An admin creates one with <span className="num">make create-admin</span> or from the Team page.
        </p>
      </div>
    </main>
  );
}
