import React, { useState } from "react";
import {
  confirmSignUpWithCognito,
  signInWithCognito,
  signUpWithCognito,
  type AuthSession,
} from "../auth/cognito";
import type { RuntimeConfig } from "../types";

interface AuthPanelProps {
  config: RuntimeConfig;
  onAuthenticated: (session: AuthSession) => void;
}

type AuthMode = "signin" | "signup" | "confirm";

export function AuthPanel({ config, onAuthenticated }: AuthPanelProps): React.ReactElement {
  const [mode, setMode] = useState<AuthMode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const missingCognito = !config.cognitoUserPoolId || !config.cognitoClientId;

  async function handleSubmit(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        const session = await signInWithCognito(config, email, password);
        onAuthenticated(session);
      } else if (mode === "signup") {
        await signUpWithCognito(config, email, password);
        setNotice("Account created. Enter the verification code sent to your email.");
        setMode("confirm");
      } else {
        await confirmSignUpWithCognito(config, email, code);
        setNotice("Email verified. You can now sign in.");
        setMode("signin");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication error.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel auth-card">
      <div className="auth-header">
        <span className="pill pill-accent">Cognito JWT</span>
        <h2>
          {mode === "signin" && "Sign in to Image Studio"}
          {mode === "signup" && "Create an Account"}
          {mode === "confirm" && "Verify Your Email"}
        </h2>
        <p className="muted">
          Uploads stream directly to private S3 and execute via Step Functions &amp; ECS Fargate.
        </p>
      </div>

      {missingCognito && (
        <div className="alert alert-warning">
          Cognito configuration is not populated in <code>/config.json</code>. Configure{" "}
          <code>COGNITO_USER_POOL_ID</code> and <code>COGNITO_CLIENT_ID</code> in container env.
        </div>
      )}

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-info">{notice}</div>}

      <form onSubmit={handleSubmit} className="stack">
        <label className="field">
          <span>Email</span>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            autoComplete="email"
          />
        </label>

        {mode !== "confirm" && (
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
            />
          </label>
        )}

        {mode === "confirm" && (
          <label className="field">
            <span>Verification Code</span>
            <input
              type="text"
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="6-digit code"
            />
          </label>
        )}

        <button type="submit" className="btn btn-primary" disabled={busy || missingCognito}>
          {busy
            ? "Working..."
            : mode === "signin"
              ? "Sign In"
              : mode === "signup"
                ? "Create Account"
                : "Confirm Email"}
        </button>
      </form>

      <div className="auth-switch">
        {mode === "signin" ? (
          <>
            <button type="button" className="link-btn" onClick={() => setMode("signup")}>
              Need an account? Sign up
            </button>
            <button type="button" className="link-btn" onClick={() => setMode("confirm")}>
              Verify code
            </button>
          </>
        ) : (
          <button type="button" className="link-btn" onClick={() => setMode("signin")}>
            Back to Sign In
          </button>
        )}
      </div>
    </section>
  );
}
