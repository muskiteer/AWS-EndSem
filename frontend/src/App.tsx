import React, { useCallback, useEffect, useState } from "react";
import { ApiClientError, listImages } from "./api/client";
import { restoreSession, signOutCognito, type AuthSession } from "./auth/cognito";
import { AuthPanel } from "./components/AuthPanel";
import { Gallery } from "./components/Gallery";
import { UploadDialog } from "./components/UploadDialog";
import { loadRuntimeConfig } from "./config";
import type { ImageRecord, RuntimeConfig } from "./types";

const ACTIVE_STATUSES = new Set(["UPLOADING", "QUEUED", "PROCESSING"]);

export function App(): React.ReactElement {
  const [config, setConfig] = useState<RuntimeConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [items, setItems] = useState<ImageRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [galleryError, setGalleryError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const loaded = await loadRuntimeConfig();
        if (!active) return;
        setConfig(loaded);
        const restored = await restoreSession(loaded);
        if (active && restored) {
          setSession(restored);
        }
      } catch (err) {
        if (active) {
          setConfigError(err instanceof Error ? err.message : "Failed to initialize application.");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const fetchGallery = useCallback(async () => {
    if (!config || !session) return;
    setLoading(true);
    setGalleryError(null);
    try {
      const result = await listImages(config.apiBaseUrl, session.idToken);
      setItems(result.items);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        signOutCognito(config);
        setSession(null);
        return;
      }
      setGalleryError(
        err instanceof ApiClientError ? `${err.code}: ${err.message}` : "Unable to load images.",
      );
    } finally {
      setLoading(false);
    }
  }, [config, session]);

  useEffect(() => {
    if (session && config) {
      void fetchGallery();
    }
  }, [session, config, fetchGallery]);

  useEffect(() => {
    if (!session || !config) return;
    const hasPending = items.some((item) => ACTIVE_STATUSES.has(item.status));
    if (!hasPending) return;

    const timer = window.setInterval(() => {
      void fetchGallery();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [items, session, config, fetchGallery]);

  function handleSignOut(): void {
    if (config) {
      signOutCognito(config);
    }
    setSession(null);
    setItems([]);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            ◈
          </div>
          <div>
            <h1>UC15 Image Studio</h1>
            <span className="subtitle">S3 Presigned • Step Functions • SQS • ECS Fargate</span>
          </div>
        </div>
        {session && (
          <div className="user-bar">
            <span className="user-email">{session.email}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleSignOut}>
              Sign Out
            </button>
          </div>
        )}
      </header>

      <main className="main-content">
        {configError && <div className="alert alert-error">{configError}</div>}
        {!config && !configError && <p className="muted">Loading runtime configuration...</p>}
        {config && !session && <AuthPanel config={config} onAuthenticated={setSession} />}
        {config && session && (
          <>
            <UploadDialog
              config={config}
              idToken={session.idToken}
              onUploadBatchCompleted={() => void fetchGallery()}
            />
            <Gallery
              config={config}
              idToken={session.idToken}
              items={items}
              loading={loading}
              error={galleryError}
              onRefresh={() => void fetchGallery()}
              onItemUpdated={(updated) =>
                setItems((prev) => prev.map((it) => (it.imageId === updated.imageId ? updated : it)))
              }
              onItemDeleted={(imageId) =>
                setItems((prev) => prev.filter((it) => it.imageId !== imageId))
              }
            />
          </>
        )}
      </main>
    </div>
  );
}

export default App;
