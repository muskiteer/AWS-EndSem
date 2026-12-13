import type { ImageRecord, PresignedPostData, RegisteredUploadItem } from "../types";

export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(
  baseUrl: string,
  path: string,
  idToken: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${idToken}`,
      ...(init.headers ?? {}),
    },
  });

  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    let message = `Request failed with status ${response.status}`;
    try {
      const errBody = (await response.json()) as { error?: { code?: string; message?: string } };
      if (errBody?.error?.code) code = errBody.error.code;
      if (errBody?.error?.message) message = errBody.error.message;
    } catch {
      // keep fallback HTTP error
    }
    if (response.status === 429) {
      message = "Too many requests. Please wait a moment and try again.";
    }
    throw new ApiClientError(response.status, code, message);
  }

  return (await response.json()) as T;
}

export async function listImages(
  baseUrl: string,
  idToken: string,
): Promise<{ items: ImageRecord[]; nextToken?: string }> {
  return apiFetch(baseUrl, "/images", idToken);
}

export async function getImage(
  baseUrl: string,
  idToken: string,
  imageId: string,
): Promise<ImageRecord> {
  return apiFetch(baseUrl, `/images/${encodeURIComponent(imageId)}`, idToken);
}

export async function registerUploads(
  baseUrl: string,
  idToken: string,
  files: Array<{ fileName: string; contentType: string; sizeBytes: number }>,
  options: { grayscale: boolean; compress: boolean },
): Promise<{ items: RegisteredUploadItem[] }> {
  return apiFetch(baseUrl, "/images", idToken, {
    method: "POST",
    body: JSON.stringify({ files, options }),
  });
}

export async function deleteImage(
  baseUrl: string,
  idToken: string,
  imageId: string,
): Promise<{ imageId: string; deleted: boolean }> {
  return apiFetch(baseUrl, `/images/${encodeURIComponent(imageId)}`, idToken, {
    method: "DELETE",
  });
}

export async function retryImage(
  baseUrl: string,
  idToken: string,
  imageId: string,
): Promise<ImageRecord> {
  return apiFetch(baseUrl, `/images/${encodeURIComponent(imageId)}/retry`, idToken, {
    method: "POST",
  });
}

export function uploadToS3PresignedPost(
  presigned: PresignedPostData,
  file: File,
  onProgress: (percent: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    Object.entries(presigned.fields).forEach(([k, v]) => {
      formData.append(k, v);
    });
    formData.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", presigned.url, true);

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && evt.total > 0) {
        onProgress(Math.min(100, Math.round((evt.loaded / evt.total) * 100)));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress(100);
        resolve();
      } else {
        reject(new Error(`S3 upload rejected with status ${xhr.status}`));
      }
    };

    xhr.onerror = () => {
      reject(new Error("Network failure during direct S3 upload."));
    };

    xhr.send(formData);
  });
}
