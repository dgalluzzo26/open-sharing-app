import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, DownloadJob } from "../api/client";

function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let val = bytes;
  let i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i += 1;
  }
  return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

function statusBadgeClass(status: DownloadJob["status"]): string {
  switch (status) {
    case "completed":
      return "badge badge-success";
    case "running":
    case "queued":
      return "badge badge-primary";
    case "failed":
      return "badge badge-danger";
    case "cancelled":
      return "badge badge-warning";
  }
}

export function DownloadQueuePage() {
  const qc = useQueryClient();

  const { data, isLoading } = useQuery({
    queryKey: ["downloads"],
    queryFn: api.listDownloads,
    refetchInterval: (q) => (q.state.data && q.state.data.active.length > 0 ? 1200 : 5000),
  });

  const cancelMut = useMutation({
    mutationFn: api.cancelDownload,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["downloads"] }),
  });

  const deleteMut = useMutation({
    mutationFn: api.deleteDownload,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["downloads"] }),
  });

  const redownloadMut = useMutation({
    mutationFn: (job: DownloadJob) =>
      api.createDownload({
        share: job.share,
        schema: job.schema,
        table: job.table,
        rowLimit: job.rowLimit,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["downloads"] }),
  });

  const active = data?.active ?? [];
  const history = data?.history ?? [];
  const completedCount = history.filter((j) => j.status === "completed").length;
  const failedCount = history.filter((j) => j.status === "failed" || j.status === "cancelled").length;

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ margin: "0 0 6px", fontSize: "var(--font-size-xl)" }}>Download Queue</h1>
        <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "var(--font-size-sm)" }}>
          Track active and previous CSV exports. Only one download per table can run at a time;
          completed tables can be re-downloaded anytime to capture updated data.
        </p>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12, marginBottom: 20 }}>
        <div className="card">
          <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>Active Downloads</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{active.length}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>Completed</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{completedCount}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>Failed / Cancelled</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{failedCount}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>Total Rows Exported</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>
            {(data?.totalRowsExported ?? 0).toLocaleString()}
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <h2 style={{ margin: "0 0 12px", fontSize: "var(--font-size-lg)" }}>Active Downloads</h2>
        {isLoading ? (
          <p style={{ color: "var(--color-text-muted)" }}>Loading queue...</p>
        ) : active.length === 0 ? (
          <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "var(--font-size-sm)" }}>
            No downloads currently in progress.
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {active.map((job) => {
              const pct =
                job.totalFiles > 0 ? Math.min(100, Math.round((job.filesProcessed / job.totalFiles) * 100)) : 10;
              return (
                <div
                  key={job.id}
                  style={{
                    border: "1px solid var(--color-border)",
                    borderRadius: "var(--radius-md)",
                    padding: 12,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
                    <div>
                      <strong>{job.tableFqn}</strong>{" "}
                      <span className={statusBadgeClass(job.status)}>{job.status}</span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => cancelMut.mutate(job.id)}
                      disabled={cancelMut.isPending}
                    >
                      Cancel
                    </button>
                  </div>
                  <div
                    style={{
                      height: 6,
                      background: "var(--color-tag)",
                      borderRadius: 999,
                      overflow: "hidden",
                      margin: "10px 0 6px",
                    }}
                  >
                    <div
                      style={{
                        width: `${pct}%`,
                        height: "100%",
                        background: "var(--color-primary)",
                        transition: "width 0.2s ease",
                      }}
                    />
                  </div>
                  <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>
                    {job.rowsWritten.toLocaleString()} rows · {job.filesProcessed}/{job.totalFiles || "?"} files ·{" "}
                    {formatBytes(job.bytesWritten)}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: "var(--font-size-lg)" }}>Previous Downloads</h2>
        {history.length === 0 ? (
          <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "var(--font-size-sm)" }}>
            No completed downloads yet. Start a CSV download from the Share Explorer.
          </p>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--font-size-sm)" }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--color-border)", textAlign: "left" }}>
                  <th style={{ padding: "8px 10px" }}>Table</th>
                  <th style={{ padding: "8px 10px" }}>Status</th>
                  <th style={{ padding: "8px 10px" }}>Rows</th>
                  <th style={{ padding: "8px 10px" }}>Size</th>
                  <th style={{ padding: "8px 10px" }}>Completed</th>
                  <th style={{ padding: "8px 10px", textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {history.map((job) => {
                  const hasActiveSameTable = active.some((a) => a.tableFqn === job.tableFqn);
                  return (
                    <tr key={job.id} style={{ borderBottom: "1px solid var(--color-border-subtle)" }}>
                      <td style={{ padding: "8px 10px" }}>
                        <code>{job.tableFqn}</code>
                        {job.error && (
                          <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-danger-text)" }}>
                            {job.error}
                          </div>
                        )}
                      </td>
                      <td style={{ padding: "8px 10px" }}>
                        <span className={statusBadgeClass(job.status)}>{job.status}</span>
                      </td>
                      <td style={{ padding: "8px 10px" }}>{job.rowsWritten.toLocaleString()}</td>
                      <td style={{ padding: "8px 10px" }}>{formatBytes(job.bytesWritten)}</td>
                      <td style={{ padding: "8px 10px", color: "var(--color-text-muted)" }}>
                        {job.completedAt ? new Date(job.completedAt).toLocaleString() : "—"}
                      </td>
                      <td style={{ padding: "8px 10px", textAlign: "right", whiteSpace: "nowrap" }}>
                        <div style={{ display: "inline-flex", gap: 6 }}>
                          {job.status === "completed" && job.hasFile && (
                            <a
                              href={api.downloadFileUrl(job.id)}
                              className="btn btn-primary btn-sm"
                              download={job.fileName ?? undefined}
                            >
                              Download CSV
                            </a>
                          )}
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={hasActiveSameTable || redownloadMut.isPending}
                            title={
                              hasActiveSameTable
                                ? "A download is already in progress for this table"
                                : "Start a fresh download for updated data"
                            }
                            onClick={() => redownloadMut.mutate(job)}
                          >
                            Re-download
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => deleteMut.mutate(job.id)}
                          >
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
