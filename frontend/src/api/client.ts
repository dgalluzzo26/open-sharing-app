export type ConnectionSource = "file" | "manual" | "env" | "demo";

export interface ShareConnectionStatus {
  connected: boolean;
  id?: string | null;
  name?: string | null;
  endpoint?: string | null;
  expirationTime?: string | null;
  source?: ConnectionSource | null;
  createdAt?: string | null;
}

export interface ShareItem {
  name: string;
  id?: string | null;
}

export interface SchemaItem {
  name: string;
  share: string;
}

export interface TableItem {
  name: string;
  schema: string;
  share: string;
  id?: string | null;
}

export interface TableColumn {
  name: string;
  type: string;
  nullable: boolean;
  metadata?: Record<string, unknown>;
}

export interface TableMetadata {
  share: string;
  schema: string;
  name: string;
  id?: string | null;
  format: string;
  columns: TableColumn[];
  partitionColumns: string[];
  version?: number | null;
  sizeBytes?: number | null;
  numFiles?: number | null;
  description?: string | null;
}

export interface TablePreviewResponse {
  share: string;
  schema: string;
  table: string;
  columns: TableColumn[];
  rows: Record<string, unknown>[];
  rowCount: number;
  truncated: boolean;
  version?: number | null;
}

export type DownloadJobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

export interface DownloadJob {
  id: string;
  share: string;
  schema: string;
  table: string;
  tableFqn: string;
  status: DownloadJobStatus;
  rowLimit?: number | null;
  rowsWritten: number;
  filesProcessed: number;
  totalFiles: number;
  bytesWritten: number;
  fileName?: string | null;
  hasFile: boolean;
  error?: string | null;
  createdAt: string;
  startedAt?: string | null;
  completedAt?: string | null;
  requestedBy: string;
}

export interface DownloadListResponse {
  active: DownloadJob[];
  history: DownloadJob[];
  totalRowsExported: number;
}

export class ApiError extends Error {
  status: number;
  activeJobId?: string;
  constructor(message: string, status: number, activeJobId?: string) {
    super(message);
    this.status = status;
    this.activeJobId = activeJobId;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    let activeJobId: string | undefined;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
      if (body?.activeJobId) activeJobId = body.activeJobId;
    } catch {
      // ignore parse error
    }
    throw new ApiError(detail, res.status, activeJobId);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getConnection: () => request<ShareConnectionStatus>("/api/connection"),

  connectManual: (body: {
    name: string;
    endpoint: string;
    bearerToken: string;
    expirationTime?: string;
  }) =>
    request<ShareConnectionStatus>("/api/connection/manual", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  connectUpload: async (file: File) => {
    const content = await file.text();
    return request<ShareConnectionStatus>("/api/connection/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fileName: file.name, content }),
    });
  },

  connectDemo: () =>
    request<ShareConnectionStatus>("/api/connection/demo", { method: "POST" }),

  disconnect: () =>
    request<ShareConnectionStatus>("/api/connection", { method: "DELETE" }),

  listShares: () => request<ShareItem[]>("/api/shares"),

  listSchemas: (share: string) =>
    request<SchemaItem[]>(`/api/shares/${encodeURIComponent(share)}/schemas`),

  listTables: (share: string, schema: string) =>
    request<TableItem[]>(
      `/api/shares/${encodeURIComponent(share)}/schemas/${encodeURIComponent(schema)}/tables`
    ),

  getTableMetadata: (share: string, schema: string, table: string) =>
    request<TableMetadata>(
      `/api/shares/${encodeURIComponent(share)}/schemas/${encodeURIComponent(schema)}/tables/${encodeURIComponent(table)}/metadata`
    ),

  previewTable: (share: string, schema: string, table: string, limit = 100) =>
    request<TablePreviewResponse>(
      `/api/shares/${encodeURIComponent(share)}/schemas/${encodeURIComponent(schema)}/tables/${encodeURIComponent(table)}/preview?limit=${limit}`
    ),

  listDownloads: () => request<DownloadListResponse>("/api/downloads"),

  createDownload: (body: {
    share: string;
    schema: string;
    table: string;
    rowLimit?: number | null;
  }) =>
    request<DownloadJob>("/api/downloads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  cancelDownload: (jobId: string) =>
    request<DownloadJob>(`/api/downloads/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),

  deleteDownload: (jobId: string) =>
    request<{ deleted: boolean }>(`/api/downloads/${encodeURIComponent(jobId)}`, {
      method: "DELETE",
    }),

  downloadFileUrl: (jobId: string) => `/api/downloads/${encodeURIComponent(jobId)}/file`,
};
