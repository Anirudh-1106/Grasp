import { lazy, Suspense, useEffect, useState } from "react";

import { Learner } from "./views/Learner";
import { Mentor } from "./views/Mentor";

// Charts (Recharts) load only with the Evidence view.
const Prove = lazy(() => import("./views/Prove").then((m) => ({ default: m.Prove })));

function parseHash() {
  const [path, query = ""] = location.hash.slice(1).split("?");
  return { path: path || "/mentor", params: new URLSearchParams(query) };
}

export function App() {
  const [route, setRoute] = useState(parseHash);
  useEffect(() => {
    const on = () => setRoute(parseHash());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const course = route.params.get("course") ?? "C0";

  if (route.path === "/learner") return <Learner />;

  const tab = (path: string, label: string) => (
    <a href={`#${path}?course=${encodeURIComponent(course)}`} aria-current={route.path === path ? "page" : undefined}>{label}</a>
  );
  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand"><img src="/app/favicon.svg" alt="" width={22} height={22} />Grasp</span>
        <nav>{tab("/mentor", "Learners")}{tab("/prove", "Evidence")}</nav>
        <span className="course">Course {course}</span>
      </header>
      <main>
        {route.path === "/prove"
          ? <Suspense fallback={<div className="page muted">Loading…</div>}><Prove course={course} /></Suspense>
          : <Mentor course={course} />}
      </main>
    </div>
  );
}
