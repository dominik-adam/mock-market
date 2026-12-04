import { useState } from "react";
import { api } from "../api";
import { navigate, useApp } from "../store";

export function Login() {
  const { setUser, toast } = useApp();
  const [mode, setMode] = useState<"login" | "signup">(
    new URLSearchParams(location.search).has("signup") ? "signup" : "login",
  );
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const r =
        mode === "signup" ? await api.signup(username, password) : await api.login(username, password);
      setUser(r.username);
      toast(
        mode === "signup"
          ? `Welcome, ${r.username}! You have $100,000 to play with.`
          : `Welcome back, ${r.username}`,
        "ok",
      );
      navigate(mode === "signup" ? "/" : "/portfolio");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card auth" onSubmit={submit}>
      <h1>{mode === "signup" ? "Create your wallet" : "Log in"}</h1>
      <p className="muted">
        {mode === "signup"
          ? "Just a username and a password. No email, no real money."
          : "Your wallet is waiting where you left it."}
      </p>
      <label className="field">
        <span>Username</span>
        <input
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          required
          minLength={3}
          maxLength={20}
          pattern="[A-Za-z0-9_]{3,20}"
          title="3-20 letters, digits or _"
          autoFocus
        />
      </label>
      <label className="field">
        <span>Password</span>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={mode === "signup" ? "new-password" : "current-password"}
          required
          minLength={8}
          maxLength={128}
        />
      </label>
      {mode === "signup" && (
        <p className="small muted">At least 8 characters. There's no password reset, so remember it.</p>
      )}
      {error && <p className="error">{error}</p>}
      <button className="btn wide" disabled={busy}>
        {busy ? "…" : mode === "signup" ? "Get my $100,000" : "Log in"}
      </button>
      <p className="small center">
        {mode === "signup" ? "Already have a wallet? " : "New here? "}
        <button
          type="button"
          className="linkish"
          onClick={() => {
            setMode(mode === "signup" ? "login" : "signup");
            setError("");
          }}
        >
          {mode === "signup" ? "Log in" : "Create one"}
        </button>
      </p>
    </form>
  );
}
