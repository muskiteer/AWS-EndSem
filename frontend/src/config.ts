import type { RuntimeConfig } from "./types";

let cachedConfig: RuntimeConfig | null = null;

export async function loadRuntimeConfig(): Promise<RuntimeConfig> {
  if (cachedConfig) {
    return cachedConfig;
  }
  const response = await fetch("/config.json", { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Failed to load runtime /config.json (${response.status})`);
  }
  const data = (await response.json()) as Partial<RuntimeConfig>;
  cachedConfig = {
    apiBaseUrl: (data.apiBaseUrl ?? "").replace(/\/+$/, ""),
    awsRegion: data.awsRegion ?? "us-east-1",
    cognitoUserPoolId: data.cognitoUserPoolId ?? "",
    cognitoClientId: data.cognitoClientId ?? "",
    maxImageBytes: Number(data.maxImageBytes ?? 10 * 1024 * 1024),
    maxBatchFiles: Number(data.maxBatchFiles ?? 10),
  };
  return cachedConfig;
}

export function resetRuntimeConfigCache(): void {
  cachedConfig = null;
}
