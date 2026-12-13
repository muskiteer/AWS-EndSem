import React, { useRef, useState } from "react";
import { ApiClientError, registerUploads, uploadToS3PresignedPost } from "../api/client";
import type { RuntimeConfig } from "../types";

const ALLOWED_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const MAX_PARALLEL_UPLOADS = 3;

interface QueuedFile {
  localId: string;
  file: File;
  progress: number;
  state: "PENDING" | "UPLOADING" | "QUEUED" | "ERROR";
  error?: string;
}

interface UploadDialogProps {
  config: RuntimeConfig;
  idToken: string;
  onUploadBatchCompleted: () => void;
}

export function UploadDialog({
  config,
  idToken,
  onUploadBatchCompleted,
}: UploadDialogProps): React.ReactElement {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [queue, setQueue] = useState<QueuedFile[]>([]);
  const [grayscale, setGrayscale] = useState(false);
  const [compress, setCompress] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  function addFiles(selected: File[]): void {
    setFormError(null);
    if (selected.length === 0) return;
    if (selected.length > config.maxBatchFiles) {
      setFormError(`Select at most ${config.maxBatchFiles} images per batch.`);
      return;
    }

    const nextQueue: QueuedFile[] = [];
    for (const file of selected) {
      if (!ALLOWED_TYPES.has(file.type)) {
        setFormError(`${file.name}: unsupported type (${file.type || "unknown"}). Use JPEG, PNG, or WebP.`);
        return;
      }
      if (file.size <= 0 || file.size > config.maxImageBytes) {
        const maxMb = (config.maxImageBytes / (1024 * 1024)).toFixed(1);
        setFormError(`${file.name}: file size must be between 1 byte and ${maxMb} MB.`);
        return;
      }
      nextQueue.push({
        localId: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
        file,
        progress: 0,
        state: "PENDING",
      });
    }
    setQueue(nextQueue);
  }

  function handleFileSelection(e: React.ChangeEvent<HTMLInputElement>): void {
    addFiles(Array.from(e.target.files ?? []));
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>): void {
    e.preventDefault();
    setDragActive(false);
    if (!busy) {
      addFiles(Array.from(e.dataTransfer.files ?? []));
    }
  }

  function updateItem(localId: string, patch: Partial<QueuedFile>): void {
    setQueue((prev) => prev.map((item) => (item.localId === localId ? { ...item, ...patch } : item)));
  }

  async function startUpload(): Promise<void> {
    if (queue.length === 0 || busy) return;
    setFormError(null);
    setBusy(true);

    try {
      const registration = await registerUploads(
        config.apiBaseUrl,
        idToken,
        queue.map((q) => ({
          fileName: q.file.name,
          contentType: q.file.type,
          sizeBytes: q.file.size,
        })),
        { grayscale, compress },
      );

      let cursor = 0;
      const items = queue.map((q, idx) => ({
        local: q,
        registered: registration.items[idx],
      }));

      async function worker(): Promise<void> {
        while (cursor < items.length) {
          const currentIndex = cursor;
          cursor += 1;
          const { local, registered } = items[currentIndex];
          updateItem(local.localId, { state: "UPLOADING", progress: 0 });
          try {
            await uploadToS3PresignedPost(registered.upload, local.file, (pct) => {
              updateItem(local.localId, { progress: pct });
            });
            updateItem(local.localId, { state: "QUEUED", progress: 100 });
          } catch (err) {
            updateItem(local.localId, {
              state: "ERROR",
              error: err instanceof Error ? err.message : "Upload failed.",
            });
          }
        }
      }

      const concurrency = Math.min(MAX_PARALLEL_UPLOADS, items.length);
      await Promise.all(Array.from({ length: concurrency }, () => worker()));
      onUploadBatchCompleted();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setFormError(`${err.code}: ${err.message}`);
      } else {
        setFormError(err instanceof Error ? err.message : "Failed to register uploads.");
      }
    } finally {
      setBusy(false);
    }
  }

  const pipelineSteps = [
    "Original S3",
    ...(grayscale ? ["Black & White"] : []),
    ...(compress ? ["Compress PNG"] : []),
    "Thumbnail 256×256 PNG",
  ];

  return (
    <section className="panel upload-panel">
      <div className="panel-head">
        <div>
          <h2>New Processing Job</h2>
          <p className="muted">
            Select up to {config.maxBatchFiles} images (JPEG, PNG, WebP • max{" "}
            {(config.maxImageBytes / (1024 * 1024)).toFixed(0)} MB) and pick your Step Functions stages.
          </p>
        </div>
        {queue.length > 0 && !busy && (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => {
              setQueue([]);
              if (fileInputRef.current) fileInputRef.current.value = "";
            }}
          >
            Clear
          </button>
        )}
      </div>

      {formError && <div className="alert alert-error">{formError}</div>}

      <div className="options-grid" role="group" aria-label="Image processing options">
        <label className="option-card option-locked">
          <input type="checkbox" checked disabled readOnly />
          <div className="option-copy">
            <div className="option-title-row">
              <span>Thumbnail Resize</span>
              <span className="pill pill-required">Required</span>
            </div>
            <span className="option-desc">256×256 PNG preview preserving aspect ratio</span>
          </div>
        </label>

        <label className={`option-card ${grayscale ? "option-selected" : ""}`}>
          <input
            type="checkbox"
            checked={grayscale}
            disabled={busy}
            onChange={(e) => setGrayscale(e.target.checked)}
          />
          <div className="option-copy">
            <div className="option-title-row">
              <span>Black &amp; White</span>
              <span className="pill">Optional</span>
            </div>
            <span className="option-desc">Grayscale filter before output &amp; thumbnail</span>
          </div>
        </label>

        <label className={`option-card ${compress ? "option-selected" : ""}`}>
          <input
            type="checkbox"
            checked={compress}
            disabled={busy}
            onChange={(e) => setCompress(e.target.checked)}
          />
          <div className="option-copy">
            <div className="option-title-row">
              <span>Compress Image</span>
              <span className="pill">Optional</span>
            </div>
            <span className="option-desc">Palette-optimized PNG compression for download</span>
          </div>
        </label>
      </div>

      <div className="pipeline-strip" aria-label="Active Step Functions path">
        <span className="pipeline-label">Step Functions Path:</span>
        <div className="pipeline-nodes">
          {pipelineSteps.map((step, i) => (
            <React.Fragment key={step}>
              {i > 0 && <span className="pipeline-arrow">→</span>}
              <span className="pipeline-node">{step}</span>
            </React.Fragment>
          ))}
        </div>
      </div>

      <div
        className={`dropzone ${dragActive ? "dropzone-active" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          if (!busy) setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        onClick={() => !busy && fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          multiple
          disabled={busy}
          onChange={handleFileSelection}
          aria-label="Choose images to upload"
          className="sr-only"
        />
        <p className="dropzone-title">
          {queue.length === 0
            ? "Drop images here, or click to browse"
            : `${queue.length} file${queue.length === 1 ? "" : "s"} ready for S3 direct upload`}
        </p>
        <span className="muted">Direct presigned POST • Up to {MAX_PARALLEL_UPLOADS} parallel streams</span>
      </div>

      {queue.length > 0 && (
        <div className="queue-footer">
          <ul className="upload-list">
            {queue.map((item) => (
              <li key={item.localId} className="upload-row">
                <div className="upload-meta">
                  <span className="file-name">{item.file.name}</span>
                  <span className={`badge badge-${item.state.toLowerCase()}`}>{item.state}</span>
                </div>
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${item.progress}%` }} />
                </div>
                {item.error && <span className="error-inline">{item.error}</span>}
              </li>
            ))}
          </ul>

          <button
            type="button"
            className="btn btn-primary btn-full"
            disabled={busy || queue.length === 0}
            onClick={startUpload}
          >
            {busy ? "Uploading to S3..." : `Start Pipeline (${queue.length} File${queue.length === 1 ? "" : "s"})`}
          </button>
        </div>
      )}
    </section>
  );
}
