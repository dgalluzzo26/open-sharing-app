import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";

export function ConnectionPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("Delta Share");
  const [endpoint, setEndpoint] = useState("");
  const [bearerToken, setBearerToken] = useState("");
  const [expirationTime, setExpirationTime] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: conn } = useQuery({
    queryKey: ["connection"],
    queryFn: api.getConnection,
  });

  const onSuccess = () => {
    setError(null);
    qc.invalidateQueries({ queryKey: ["connection"] });
    qc.invalidateQueries({ queryKey: ["shares"] });
    navigate("/");
  };

  const onError = (err: unknown) => {
    setError(err instanceof ApiError || err instanceof Error ? err.message : "Connection failed");
  };

  const manualMut = useMutation({
    mutationFn: () =>
      api.connectManual({
        name,
        endpoint,
        bearerToken,
        expirationTime: expirationTime || undefined,
      }),
    onSuccess,
    onError,
  });

  const uploadMut = useMutation({
    mutationFn: (file: File) => api.connectUpload(file),
    onSuccess,
    onError,
  });

  const demoMut = useMutation({
    mutationFn: api.connectDemo,
    onSuccess,
    onError,
  });

  const disconnectMut = useMutation({
    mutationFn: api.disconnect,
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: ["connection"] });
      qc.invalidateQueries({ queryKey: ["shares"] });
    },
  });

  return (
    <div style={{ maxWidth: 920 }}>
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ margin: "0 0 6px", fontSize: "var(--font-size-xl)" }}>Share Connection</h1>
        <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "var(--font-size-sm)" }}>
          Connect to a Delta Sharing server by uploading your <code>config.share</code> profile file
          or entering the sharing endpoint URL and bearer token directly.
        </p>
      </div>

      {error && (
        <div
          className="card"
          style={{
            marginBottom: 16,
            background: "var(--color-danger-bg)",
            borderColor: "var(--color-danger-border)",
            color: "var(--color-danger-text)",
          }}
        >
          {error}
        </div>
      )}

      {conn?.connected && (
        <div className="card" style={{ marginBottom: 20 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
                <strong>{conn.name}</strong>
                <span className="badge badge-success">Connected</span>
                {conn.source && <span className="badge">{conn.source}</span>}
              </div>
              <div style={{ fontSize: "var(--font-size-xs)", color: "var(--color-text-muted)" }}>
                Endpoint: <code>{conn.endpoint}</code>
                {conn.expirationTime && <> · Expires: {conn.expirationTime}</>}
              </div>
            </div>
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() => disconnectMut.mutate()}
              disabled={disconnectMut.isPending}
            >
              Disconnect
            </button>
          </div>
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div className="card">
          <h2 style={{ margin: "0 0 8px", fontSize: "var(--font-size-lg)" }}>
            Upload config.share file
          </h2>
          <p style={{ margin: "0 0 14px", fontSize: "var(--font-size-sm)", color: "var(--color-text-muted)" }}>
            Select the JSON credential file downloaded from your Databricks / Delta Sharing provider.
          </p>
          <input
            type="file"
            accept=".share,.json,application/json"
            className="input"
            onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            style={{ marginBottom: 12 }}
          />
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selectedFile || uploadMut.isPending}
            onClick={() => selectedFile && uploadMut.mutate(selectedFile)}
          >
            {uploadMut.isPending ? "Connecting..." : "Upload & Connect"}
          </button>
        </div>

        <div className="card">
          <h2 style={{ margin: "0 0 8px", fontSize: "var(--font-size-lg)" }}>
            Enter URL &amp; Token
          </h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              manualMut.mutate();
            }}
            style={{ display: "flex", flexDirection: "column", gap: 10 }}
          >
            <label style={{ fontSize: "var(--font-size-xs)", fontWeight: 600 }}>
              Connection Name
              <input
                className="input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="My Open Share"
                style={{ marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: "var(--font-size-xs)", fontWeight: 600 }}>
              Sharing Endpoint URL
              <input
                className="input"
                required
                value={endpoint}
                onChange={(e) => setEndpoint(e.target.value)}
                placeholder="https://sharing.delta.io/delta-sharing/"
                style={{ marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: "var(--font-size-xs)", fontWeight: 600 }}>
              Bearer Token
              <input
                className="input"
                type="password"
                required
                value={bearerToken}
                onChange={(e) => setBearerToken(e.target.value)}
                placeholder="Paste bearer token"
                style={{ marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: "var(--font-size-xs)", fontWeight: 600 }}>
              Expiration Time (optional)
              <input
                className="input"
                value={expirationTime}
                onChange={(e) => setExpirationTime(e.target.value)}
                placeholder="2027-01-01T00:00:00Z"
                style={{ marginTop: 4 }}
              />
            </label>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={manualMut.isPending || !endpoint || !bearerToken}
            >
              {manualMut.isPending ? "Validating & Connecting..." : "Connect"}
            </button>
          </form>
        </div>
      </div>

      <div className="card" style={{ marginTop: 16, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <strong>Want to try the app right away?</strong>
          <div style={{ fontSize: "var(--font-size-sm)", color: "var(--color-text-muted)" }}>
            Load the built-in demo share with sample FEMA, weather, and supply chain tables.
          </div>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => demoMut.mutate()}
          disabled={demoMut.isPending}
        >
          {demoMut.isPending ? "Loading..." : "Load Demo Share"}
        </button>
      </div>
    </div>
  );
}
