import { Navigate } from "react-router-dom";
import { LoginPage } from "../components/LoginPage";
import { useAuth } from "../context/AuthContext";
import { LoadingState } from "../components/LoadingState";

// Public login route. While the session is being checked we show a loader (so we don't flash the
// login screen for an already-authenticated user). On success the status flips to "authenticated"
// and the guard below redirects to the app.
export function LoginRoute() {
  const { status, setAuthenticated } = useAuth();
  if (status === "checking") return <LoadingState label="Checking session…" />;
  if (status === "authenticated") return <Navigate to="/connections" replace />;
  return <LoginPage onLoginSuccess={(u) => setAuthenticated(u)} />;
}
