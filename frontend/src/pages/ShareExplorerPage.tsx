import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError, TableItem } from "../api/client";

function SchemaNode({
  share,
  schema,
  selected,
  filter,
  activeFqns,
  onSelect,
}: {
  share: string;
  schema: string;
  selected: TableItem | null;
  filter: string;
  activeFqns: Set<string>;
  onSelect: (t: TableItem) => void;
}) {
  const [open, setOpen] = useState(true);
  const { data: tables, isLoading } = useQuery({
    queryKey: ["tables", share, schema],
    queryFn: () => api.listTables(share, schema),
    enabled: open,
  });

  const filtered = (tables ?? []).filter((t) =>
    !filter ? true : `${share}.${schema}.${t.name}`.toLowerCase().includes(filter.toLowerCase())
  );

  return (
    <div style={{ marginLeft: 12 }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          width: "100%",
          padding: "5px 6px",
          border: "none",
          background: "transparent",
          color: "var(--color-text)",
          cursor: "pointer",
          fontSize: "var(--font-size-sm)",
          fontWeight: 500,
          textAlign: "left",
        }}
      >
        <span>{open ? "▾" : "▸"}</span>
        <span>{schema}</span>
      </button>
      {open && (
        <div style={{ marginLeft: 14 }}>
          {isLoading && (
            <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)", padding: "4px 6px" }}>
              Loading tables...
            </div>
          )}
          {filtered.map((t) => {
            const fqn = `${t.share}.${t.schema}.${t.name}`;
            const isSelected =
              selected?.share === t.share && selected?.schema === t.schema && selected?.name === t.name;
            const isDownloading = activeFqns.has(fqn);
            return (
              <button
                key={fqn}
                type="button"
                onClick={() => onSelect(t)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 6,
                  width: "100%",
                  padding: "6px 8px",
                  borderRadius: "var(--radius-sm)",
                  border: "none",
                  background: isSelected ? "var(--color-primary-subtle)" : "transparent",
                  color: isSelected ? "var(--color-primary-hover)" : "var(--color-text)",
                  fontWeight: isSelected ? 600 : 400,
                  cursor: "pointer",
                  fontSize: "var(--font-size-sm)",
                  textAlign: "left",
                }}
              >
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {t.name}
                </span>
                {isDownloading && <span className="badge badge-primary">Downloading</span>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ShareNode({
  share,
  selected,
  filter,
  activeFqns,
  onSelect,
}: {
  share: string;
  selected: TableItem | null;
  filter: string;
  activeFqns: Set<string>;
  onSelect: (t: TableItem) => void;
}) {
  const [open, setOpen] = useState(true);
  const { data: schemas, isLoading } = useQuery({
    queryKey: ["schemas", share],
    queryFn: () => api.listSchemas(share),
    enabled: open,
  });

  return (
    <div style={{ marginBottom: 8 }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          width: "100%",
          padding: "6px 6px",
          border: "none",
          background: "transparent",
          color: "var(--color-text)",
          cursor: "pointer",
          fontSize: "var(--font-size-sm)",
          fontWeight: 700,
          textAlign: "left",
        }}
      >
        <span>{open ? "▾" : "▸"}</span>
        <span>{share}</span>
      </button>
      {open && (
        <div>
          {isLoading && (
            <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)", paddingLeft: 18 }}>
              Loading schemas...
            </div>
          )}
          {(schemas ?? []).map((s) => (
            <SchemaNode
              key={`${share}.${s.name}`}
              share={share}
              schema={s.name}
              selected={selected}
              filter={filter}
              activeFqns={activeFqns}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function ShareExplorerPage() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<TableItem | null>(null);
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState<"preview" | "schema">("preview");
  const [previewLimit, setPreviewLimit] = useState(50);
  const [downloadLimit, setDownloadLimit] = useState<string>("");
  const [notice, setNotice] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const { data: conn } = useQuery({
    queryKey: ["connection"],
    queryFn: api.getConnection,
  });

  const { data: shares, isLoading: sharesLoading } = useQuery({
    queryKey: ["shares"],
    queryFn: api.listShares,
    enabled: Boolean(conn?.connected),
  });

  const { data: downloads } = useQuery({
    queryKey: ["downloads"],
    queryFn: api.listDownloads,
    refetchInterval: (q) => (q.state.data && q.state.data.active.length > 0 ? 1500 : 10000),
  });

  const { data: meta, isLoading: metaLoading } = useQuery({
    queryKey: ["metadata", selected?.share, selected?.schema, selected?.name],
    queryFn: () => api.getTableMetadata(selected!.share, selected!.schema, selected!.name),
    enabled: Boolean(selected),
  });

  const {
    data: preview,
    isLoading: previewLoading,
    error: previewError,
    refetch: refetchPreview,
  } = useQuery({
    queryKey: ["preview", selected?.share, selected?.schema, selected?.name, previewLimit],
    queryFn: () => api.previewTable(selected!.share, selected!.schema, selected!.name, previewLimit),
    enabled: Boolean(selected && tab === "preview"),
  });

  const activeFqns = new Set((downloads?.active ?? []).map((j) => j.tableFqn));
  const selectedFqn = selected ? `${selected.share}.${selected.schema}.${selected.name}` : null;
  const isSelectedDownloading = Boolean(selectedFqn && activeFqns.has(selectedFqn));

  const downloadMut = useMutation({
    mutationFn: () =>
      api.createDownload({
        share: selected!.share,
        schema: selected!.schema,
        table: selected!.name,
        rowLimit: downloadLimit ? Number(downloadLimit) : null,
      }),
    onSuccess: (job) => {
      setNotice({
        kind: "info",
        text: `Queued CSV download for ${job.tableFqn}. Track progress in the Download Queue.`,
      });
      qc.invalidateQueries({ queryKey: ["downloads"] });
    },
    onError: (err) => {
      setNotice({
        kind: "error",
        text: err instanceof ApiError || err instanceof Error ? err.message : "Could not start download",
      });
    },
  });

  if (conn && !conn.connected) {
    return (
      <div className="card" style={{ maxWidth: 640 }}>
        <h1 style={{ margin: "0 0 8px", fontSize: "var(--font-size-xl)" }}>Connect to an Open Share</h1>
        <p style={{ margin: "0 0 16px", color: "var(--color-text-muted)" }}>
          Upload your Delta Sharing <code>config.share</code> file or enter your sharing URL and
          bearer token to browse shared tables, preview data, and queue CSV downloads.
        </p>
        <Link to="/connection" className="btn btn-primary">
          Configure Share Connection
        </Link>
      </div>
    );
  }

  return (
    <div style={{ display: "grid", gridTemplateColumns: "290px 1fr", gap: 16, height: "calc(100vh - 104px)" }}>
      {/* Left tree pane */}
      <div className="card" style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
        <div style={{ marginBottom: 10 }}>
          <strong style={{ fontSize: "var(--font-size-sm)" }}>Shared Catalog</strong>
        </div>
        <input
          className="input"
          placeholder="Filter tables..."
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={{ marginBottom: 12 }}
        />
        <div style={{ flex: 1, overflowY: "auto" }}>
          {sharesLoading && <div style={{ color: "var(--color-text-muted)", fontSize: "var(--font-size-sm)" }}>Loading shares...</div>}
          {(shares ?? []).map((sh) => (
            <ShareNode
              key={sh.name}
              share={sh.name}
              selected={selected}
              filter={filter}
              activeFqns={activeFqns}
              onSelect={(t) => {
                setSelected(t);
                setNotice(null);
              }}
            />
          ))}
        </div>
      </div>

      {/* Right detail & preview pane */}
      <div className="card" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
        {!selected ? (
          <div style={{ margin: "auto", textAlign: "center", color: "var(--color-text-muted)" }}>
            <h2 style={{ margin: "0 0 6px", color: "var(--color-text)", fontSize: "var(--font-size-lg)" }}>
              Select a shared table
            </h2>
            <p style={{ margin: 0, fontSize: "var(--font-size-sm)" }}>
              Choose a table from the left to preview rows, inspect its schema, or queue a CSV download.
            </p>
          </div>
        ) : (
          <>
            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                justifyContent: "space-between",
                gap: 12,
                paddingBottom: 12,
                borderBottom: "1px solid var(--color-border-subtle)",
              }}
            >
              <div>
                <h1 style={{ margin: "0 0 4px", fontSize: "var(--font-size-lg)" }}>
                  {selected.share}.{selected.schema}.{selected.name}
                </h1>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  {meta?.version != null && <span className="badge">v{meta.version}</span>}
                  {meta?.format && <span className="badge">{meta.format}</span>}
                  {meta?.columns && <span className="badge">{meta.columns.length} columns</span>}
                  {meta?.description && (
                    <span style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>
                      {meta.description}
                    </span>
                  )}
                </div>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <select
                  className="select"
                  value={downloadLimit}
                  onChange={(e) => setDownloadLimit(e.target.value)}
                  style={{ width: 130 }}
                  aria-label="CSV row limit"
                >
                  <option value="">All rows</option>
                  <option value="1000">1,000 rows</option>
                  <option value="10000">10,000 rows</option>
                  <option value="100000">100,000 rows</option>
                </select>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={isSelectedDownloading || downloadMut.isPending}
                  title={
                    isSelectedDownloading
                      ? "A download is already in progress for this table"
                      : "Queue a CSV download for this table"
                  }
                  onClick={() => downloadMut.mutate()}
                >
                  {isSelectedDownloading ? "Download in progress..." : "Download CSV"}
                </button>
              </div>
            </div>

            {notice && (
              <div
                style={{
                  marginTop: 10,
                  padding: "8px 12px",
                  borderRadius: "var(--radius-md)",
                  fontSize: "var(--font-size-sm)",
                  background: notice.kind === "error" ? "var(--color-danger-bg)" : "var(--color-primary-subtle)",
                  color: notice.kind === "error" ? "var(--color-danger-text)" : "var(--color-primary-hover)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                }}
              >
                <span>{notice.text}</span>
                {notice.kind === "info" && <Link to="/downloads">View Queue →</Link>}
              </div>
            )}

            {/* Tabs */}
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 12, marginBottom: 10 }}>
              <button
                type="button"
                className={`btn btn-sm ${tab === "preview" ? "btn-primary" : ""}`}
                onClick={() => setTab("preview")}
              >
                Data Preview
              </button>
              <button
                type="button"
                className={`btn btn-sm ${tab === "schema" ? "btn-primary" : ""}`}
                onClick={() => setTab("schema")}
              >
                Schema &amp; Metadata
              </button>
              <div style={{ flex: 1 }} />
              {tab === "preview" && (
                <>
                  <select
                    className="select"
                    value={previewLimit}
                    onChange={(e) => setPreviewLimit(Number(e.target.value))}
                    style={{ width: 120 }}
                    aria-label="Preview row limit"
                  >
                    <option value={25}>25 rows</option>
                    <option value={50}>50 rows</option>
                    <option value={100}>100 rows</option>
                    <option value={250}>250 rows</option>
                  </select>
                  <button type="button" className="btn btn-sm" onClick={() => refetchPreview()}>
                    Refresh
                  </button>
                </>
              )}
            </div>

            {/* Tab content */}
            <div style={{ flex: 1, overflow: "auto", border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-md)" }}>
              {tab === "preview" ? (
                previewLoading ? (
                  <div style={{ padding: 20, color: "var(--color-text-muted)" }}>Loading preview...</div>
                ) : previewError ? (
                  <div style={{ padding: 20, color: "var(--color-danger-text)" }}>
                    Failed to load preview: {previewError instanceof Error ? previewError.message : "Unknown error"}
                  </div>
                ) : !preview || preview.rows.length === 0 ? (
                  <div style={{ padding: 20, color: "var(--color-text-muted)" }}>No rows returned.</div>
                ) : (
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--font-size-xs)" }}>
                    <thead>
                      <tr style={{ background: "var(--color-bg)", position: "sticky", top: 0 }}>
                        {preview.columns.map((c) => (
                          <th
                            key={c.name}
                            style={{
                              padding: "8px 10px",
                              textAlign: "left",
                              borderBottom: "1px solid var(--color-border)",
                              whiteSpace: "nowrap",
                            }}
                          >
                            <div>{c.name}</div>
                            <div style={{ fontWeight: 400, color: "var(--color-text-muted)", fontFamily: "var(--font-mono)" }}>
                              {c.type}
                            </div>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {preview.rows.map((row, idx) => (
                        <tr key={idx} style={{ borderBottom: "1px solid var(--color-border-subtle)" }}>
                          {preview.columns.map((c) => (
                            <td
                              key={c.name}
                              style={{
                                padding: "6px 10px",
                                whiteSpace: "nowrap",
                                maxWidth: 280,
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                              }}
                              title={row[c.name] == null ? "" : String(row[c.name])}
                            >
                              {row[c.name] == null ? (
                                <span style={{ color: "var(--color-text-muted)" }}>null</span>
                              ) : (
                                String(row[c.name])
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )
              ) : metaLoading ? (
                <div style={{ padding: 20, color: "var(--color-text-muted)" }}>Loading metadata...</div>
              ) : (
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--font-size-sm)" }}>
                  <thead>
                    <tr style={{ background: "var(--color-bg)", textAlign: "left" }}>
                      <th style={{ padding: "8px 10px", borderBottom: "1px solid var(--color-border)" }}>Column</th>
                      <th style={{ padding: "8px 10px", borderBottom: "1px solid var(--color-border)" }}>Type</th>
                      <th style={{ padding: "8px 10px", borderBottom: "1px solid var(--color-border)" }}>Nullable</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(meta?.columns ?? []).map((c) => (
                      <tr key={c.name} style={{ borderBottom: "1px solid var(--color-border-subtle)" }}>
                        <td style={{ padding: "8px 10px" }}>
                          <code>{c.name}</code>
                        </td>
                        <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", fontSize: "var(--font-size-xs)" }}>
                          {c.type}
                        </td>
                        <td style={{ padding: "8px 10px" }}>{c.nullable ? "Yes" : "No"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
