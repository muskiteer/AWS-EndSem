export type ImageStatus = "UPLOADING" | "QUEUED" | "PROCESSING" | "READY" | "FAILED";

export interface ProcessingOptions {
  thumbnail: boolean;
  grayscale: boolean;
  compress: boolean;
}

export interface RuntimeConfig {
  apiBaseUrl: string;
  awsRegion: string;
  cognitoUserPoolId: string;
  cognitoClientId: string;
  maxImageBytes: number;
  maxBatchFiles: number;
}

export interface ImageRecord {
  imageId: string;
  fileName: string;
  contentType: string;
  sizeBytes: number;
  status: ImageStatus;
  options?: ProcessingOptions;
  appliedStages?: string[];
  createdAt: string;
  updatedAt: string;
  attemptCount: number;
  thumbnailUrl: string | null;
  thumbnailDownloadUrl?: string | null;
  compressedUrl?: string | null;
  compressedDownloadUrl?: string | null;
  compressedSizeBytes?: number;
  compressedWidth?: number;
  compressedHeight?: number;
  errorCode?: string;
  thumbWidth?: number;
  thumbHeight?: number;
  thumbSizeBytes?: number;
}

export interface PresignedPostData {
  url: string;
  fields: Record<string, string>;
}

export interface RegisteredUploadItem {
  imageId: string;
  fileName: string;
  contentType: string;
  sizeBytes: number;
  status: ImageStatus;
  options?: ProcessingOptions;
  inputKey: string;
  expiresInSeconds: number;
  upload: PresignedPostData;
}
