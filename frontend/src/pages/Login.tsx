import { useState, type FormEvent } from "react";

import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";

export function Login() {
  const { login } = useAuth();
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const [username, email, password] = ["username", "email", "password"].map((k) => String(form.get(k) ?? ""));
    setBusy(true);
    setError("");
    try {
      if (creating) await api.register(username, email, password);
      await login(email, password);
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4">
        <h1 className="text-xl font-semibold">{creating ? "Create an account" : "Sign in"}</h1>
        {creating && (
          <label className="block text-sm">
            Username
            <input className="field mt-1" name="username" required minLength={3} autoComplete="username" />
          </label>
        )}
        <label className="block text-sm">
          Email
          <input className="field mt-1" name="email" type="email" required autoComplete="email" />
        </label>
        <label className="block text-sm">
          Password
          <input
            className="field mt-1"
            name="password"
            type="password"
            required
            minLength={creating ? 10 : 1}
            autoComplete={creating ? "new-password" : "current-password"}
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <button className="btn btn-primary w-full" disabled={busy}>
          {creating ? "Create account" : "Sign in"}
        </button>
        <button type="button" className="min-h-11 w-full text-sm text-accent" onClick={() => setCreating(!creating)}>
          {creating ? "I already have an account" : "Create an account"}
        </button>
      </form>
    </main>
  );
}
