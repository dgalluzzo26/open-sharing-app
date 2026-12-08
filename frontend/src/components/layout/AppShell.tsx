import { useEffect, useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import styles from "./AppShell.module.css";

export function AppShell() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = localStorage.getItem("open-sharing-theme");
    return saved === "dark" ? "dark" : "light";
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("open-sharing-theme", theme);
  }, [theme]);

  const { data: conn } = useQuery({
    queryKey: ["connection"],
    queryFn: api.getConnection,
  });

  const { data: downloads } = useQuery({
    queryKey: ["downloads"],
    queryFn: api.listDownloads,
    refetchInterval: (q) => (q.state.data && q.state.data.active.length > 0 ? 1500 : 10000),
  });

  const activeCount = downloads?.active.length ?? 0;

  return (
    <div className={styles.shell}>
      <header className={styles.topbar}>
        <Link to="/" className={styles.brand}>
          <span className={styles.logoMark}>DS</span>
          <span>Open Sharing Explorer</span>
        </Link>
        {conn?.connected ? (
          <span className="badge badge-success" title={conn.endpoint ?? ""}>
            Connected: {conn.name}
          </span>
        ) : (
          <span className="badge badge-warning">Not connected</span>
        )}
        <div className={styles.spacer} />
        {activeCount > 0 && (
          <Link to="/downloads" className="badge badge-primary">
            {activeCount} active download{activeCount > 1 ? "s" : ""}
          </Link>
        )}
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
        >
          {theme === "light" ? "Dark mode" : "Light mode"}
        </button>
      </header>

      <div className={styles.body}>
        <nav className={styles.nav} aria-label="Primary">
          <div className={styles.sectionTitle}>Explore</div>
          <NavLink
            to="/"
            end
            className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}
          >
            <span>Share Explorer</span>
          </NavLink>
          <NavLink
            to="/downloads"
            className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}
          >
            <span>Download Queue</span>
            {activeCount > 0 && <span className={styles.navBadge}>{activeCount}</span>}
          </NavLink>

          <div className={styles.sectionTitle}>Configuration</div>
          <NavLink
            to="/connection"
            className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}
          >
            <span>Share Connection</span>
          </NavLink>
        </nav>

        <main className={styles.main}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
