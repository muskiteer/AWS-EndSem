import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserAttribute,
  CognitoUserPool,
  CognitoUserSession,
} from "amazon-cognito-identity-js";
import type { RuntimeConfig } from "../types";

export interface AuthSession {
  email: string;
  idToken: string;
}

function getUserPool(cfg: RuntimeConfig): CognitoUserPool {
  if (!cfg.cognitoUserPoolId || !cfg.cognitoClientId) {
    throw new Error("Cognito User Pool configuration is missing in /config.json.");
  }
  return new CognitoUserPool({
    UserPoolId: cfg.cognitoUserPoolId,
    ClientId: cfg.cognitoClientId,
  });
}

export async function restoreSession(cfg: RuntimeConfig): Promise<AuthSession | null> {
  if (!cfg.cognitoUserPoolId || !cfg.cognitoClientId) {
    return null;
  }
  const pool = getUserPool(cfg);
  const currentUser = pool.getCurrentUser();
  if (!currentUser) {
    return null;
  }
  return new Promise((resolve) => {
    currentUser.getSession((err: Error | null, session: CognitoUserSession | null) => {
      if (err || !session || !session.isValid()) {
        resolve(null);
        return;
      }
      const payload = session.getIdToken().decodePayload();
      resolve({
        email: String(payload.email ?? currentUser.getUsername()),
        idToken: session.getIdToken().getJwtToken(),
      });
    });
  });
}

export async function signInWithCognito(
  cfg: RuntimeConfig,
  email: string,
  password: string,
): Promise<AuthSession> {
  const pool = getUserPool(cfg);
  const user = new CognitoUser({ Username: email.trim(), Pool: pool });
  const authDetails = new AuthenticationDetails({
    Username: email.trim(),
    Password: password,
  });

  return new Promise((resolve, reject) => {
    user.authenticateUser(authDetails, {
      onSuccess(session) {
        const payload = session.getIdToken().decodePayload();
        resolve({
          email: String(payload.email ?? email.trim()),
          idToken: session.getIdToken().getJwtToken(),
        });
      },
      onFailure(err) {
        reject(new Error(err?.message ?? "Authentication failed."));
      },
      newPasswordRequired() {
        reject(new Error("Account requires a password reset in Cognito before signing in."));
      },
    });
  });
}

export async function signUpWithCognito(
  cfg: RuntimeConfig,
  email: string,
  password: string,
): Promise<void> {
  const pool = getUserPool(cfg);
  const attrs = [new CognitoUserAttribute({ Name: "email", Value: email.trim() })];
  return new Promise((resolve, reject) => {
    pool.signUp(email.trim(), password, attrs, [], (err) => {
      if (err) {
        reject(new Error(err.message ?? "Sign-up failed."));
        return;
      }
      resolve();
    });
  });
}

export async function confirmSignUpWithCognito(
  cfg: RuntimeConfig,
  email: string,
  code: string,
): Promise<void> {
  const pool = getUserPool(cfg);
  const user = new CognitoUser({ Username: email.trim(), Pool: pool });
  return new Promise((resolve, reject) => {
    user.confirmRegistration(code.trim(), true, (err) => {
      if (err) {
        reject(new Error(err.message ?? "Verification failed."));
        return;
      }
      resolve();
    });
  });
}

export function signOutCognito(cfg: RuntimeConfig): void {
  if (!cfg.cognitoUserPoolId || !cfg.cognitoClientId) {
    return;
  }
  const pool = getUserPool(cfg);
  pool.getCurrentUser()?.signOut();
}
