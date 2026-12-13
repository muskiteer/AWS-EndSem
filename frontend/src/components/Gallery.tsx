import React, { useState } from "react";
import { ApiClientError, deleteImage, getImage, retryImage } from "../api/client";
import type { ImageRecord, RuntimeConfig } from "../types";

interface GalleryProps {
  config: RuntimeConfig;
  idToken: string;
  items: ImageRecord[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onItemUpdated: (updated: ImageRecord) => void;
  onItemDeleted: (imageId: string) => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatSavings(original: number, compressed?: number): string | null {
  if (!compressed || original <= 0) return null;
  const pct = Math.round(((original - compressed) / original) * 100);
  const sign = pct >= 0 ? `-${pct}%` : `+${Math.abs(pct)}%`;
  return `${formatBytes(original)} → ${formatBytes(compressed)} (${sign})`;
}

export function Gallery({
  config,
  idToken,
  items,
  loading,
  error,
  onRefresh,
  onItemUpdated,
  onItemDeleted,
}: GalleryProps): React.ReactElement {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [refreshedIds, setRefreshedIds] = useState<Set<string>>(new Set());

  async function handleThumbnailError(item: ImageRecord): Promise<void> {
    if (refreshedIds.has(item.imageId)) return;
    setRefreshedIds((prev) => new Set(prev).add(item.imageId));
    try {
      const fresh = await getImage(config.apiBaseUrl, idToken, item.imageId);
      onItemUpdated(fresh);
    } catch {
      // User can manually refresh
    }
  }

  async function handleDelete(imageId: string): Promise<void> {
    setBusyId(imageId);
    setActionError(null);
    try {
      await deleteImage(config.apiBaseUrl, idToken, imageId);
      onItemDeleted(imageId);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? `${err.code}: ${err.message}` : "Delete failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleRetry(imageId: string): Promise<void> {
    setBusyId(imageId);
    setActionError(null);
    try {
      const updated = await retryImage(config.apiBaseUrl, idToken, imageId);
      onItemUpdated(updated);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? `${err.code}: ${err.message}` : "Retry failed.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Processed Gallery</h2>
          <p className="muted">
            {items.length} item{items.length === 1 ? "" : "s"} • Auto-updates while Step Functions executes
          </p>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRefresh} disabled={loading}>
          {loading ? "Syncing..." : "Refresh"}
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {actionError && <div className="alert alert-error">{actionError}</div>}

      {!loading && items.length === 0 && !error && (
        <div className="empty-state">
          <p>No images yet. Choose pipeline options above and upload to run Step Functions + ECS Fargate.</p>
        </div>
      )}

      <div className="gallery-grid">
        {items.map((item) => {
          const savings = formatSavings(item.sizeBytes, item.compressedSizeBytes);
          const stages = item.appliedStages ?? [];
          const hasGrayscale = stages.includes("GRAYSCALE") || item.options?.grayscale;
          const hasCompress = stages.includes("COMPRESS") || item.options?.compress;

          return (
            <article key={item.imageId} className="gallery-card">
              <div className="thumb-box">
                {item.status === "READY" && item.thumbnailUrl ? (
                  <img
                    src={item.thumbnailUrl}
                    alt={item.fileName}
                    onError={() => void handleThumbnailError(item)}
                  />
                ) : (
                  <div className="thumb-placeholder">
                    <span className={`badge badge-${item.status.toLowerCase()}`}>{item.status}</span>
                  </div>
                )}
                <span className={`status-dot badge badge-${item.status.toLowerCase()}`}>{item.status}</span>
              </div>

              <div className="gallery-info">
                <div className="gallery-title-row">
                  <strong title={item.fileName}>{item.fileName}</strong>
                </div>

                <div className="stage-pills">
                  <span className="pill">Thumb</span>
                  {hasGrayscale && <span className="pill pill-accent">B&amp;W</span>}
                  {hasCompress && <span className="pill pill-success">Compressed</span>}
                </div>

                <div className="meta-line">
                  <span title={`${item.sizeBytes.toLocaleString()} bytes`}>
                    Original: {formatBytes(item.sizeBytes)}
                  </span>
                </div>

                {item.thumbWidth && item.thumbHeight ? (
                  <div className="meta-line">
                    <span title={item.thumbSizeBytes ? `${item.thumbSizeBytes.toLocaleString()} bytes` : undefined}>
                      Thumb:{" "}
                      {item.thumbSizeBytes !== undefined ? `${formatBytes(item.thumbSizeBytes)} • ` : ""}
                      {item.thumbWidth}×{item.thumbHeight} PNG
                    </span>
                  </div>
                ) : null}

                {savings && (
                  <div
                    className="savings-line"
                    title={
                      item.compressedSizeBytes
                        ? `${item.compressedSizeBytes.toLocaleString()} bytes`
                        : undefined
                    }
                  >
                    Compressed: {savings}
                    {item.compressedWidth && item.compressedHeight
                      ? ` • ${item.compressedWidth}×${item.compressedHeight} PNG`
                      : " PNG"}
                  </div>
                )}

                <div className="meta-line">
                  <span>{new Date(item.createdAt).toLocaleString()}</span>
                </div>

                {item.status === "FAILED" && item.errorCode && (
                  <div className="error-inline">Error: {item.errorCode}</div>
                )}

                <div className="card-actions">
                  {item.status === "READY" && (item.thumbnailDownloadUrl || item.thumbnailUrl) && (
                    <a
                      href={item.thumbnailDownloadUrl ?? item.thumbnailUrl ?? undefined}
                      download
                      className="btn btn-secondary btn-sm"
                    >
                      Download Thumb
                    </a>
                  )}
                  {item.status === "READY" && (item.compressedDownloadUrl || item.compressedUrl) && (
                    <a
                      href={item.compressedDownloadUrl ?? item.compressedUrl ?? undefined}
                      download
                      className="btn btn-primary btn-sm"
                    >
                      Download Compressed
                    </a>
                  )}
                  {item.status === "FAILED" && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={busyId === item.imageId}
                      onClick={() => void handleRetry(item.imageId)}
                    >
                      Retry
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-ghost-danger btn-sm"
                    disabled={busyId === item.imageId}
                    onClick={() => void handleDelete(item.imageId)}
                  >
                    Delete
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
