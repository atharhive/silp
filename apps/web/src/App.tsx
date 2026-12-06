import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { SkeletonRows } from "@/design";
import { useAuth } from "@/lib/auth";
import { LiveProvider } from "@/lib/live";
import { ProjectProvider } from "@/lib/project";
import { Shell } from "@/layout/Shell";
import { Approvals } from "@/pages/Approvals";
import { Audit } from "@/pages/Audit";
import { Bids } from "@/pages/Bids";
import { Files } from "@/pages/Files";
import { JobDetail } from "@/pages/JobDetail";
import { Inventions } from "@/pages/Inventions";
import { Jobs } from "@/pages/Jobs";
import { Login } from "@/pages/Login";
import { NotFound } from "@/pages/NotFound";
import { Costs } from "@/pages/Costs";
import { Team } from "@/pages/Team";
import { TimeMachine } from "@/pages/TimeMachine";
import { Overview } from "@/pages/Overview";

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") {
    return (
      <div className="mx-auto max-w-sm pt-24">
        <SkeletonRows rows={3} />
      </div>
    );
  }
  if (status === "signed-out") {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return <>{children}</>;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        element={
          <RequireAuth>
            <LiveProvider>
              <ProjectProvider>
                <Shell />
              </ProjectProvider>
            </LiveProvider>
          </RequireAuth>
        }
      >
        <Route index element={<Overview />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="jobs/:id" element={<JobDetail />} />
        <Route path="jobs/:id/bids" element={<Bids />} />
        <Route path="files" element={<Files />} />
        <Route path="audit" element={<Audit />} />
        <Route path="inventions" element={<Inventions />} />
        <Route path="team" element={<Team />} />
        <Route path="costs" element={<Costs />} />
        <Route path="time" element={<TimeMachine />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
