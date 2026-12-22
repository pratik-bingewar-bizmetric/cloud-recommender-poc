import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { LoadingState } from "../components/LoadingState";

// Microsoft OAuth returns to the SPA after the backend has set the session cookie. We simply
// re-check the session and route into the app. The backend performed the full OAuth exchange
// (state/PKCE/nonce/browser-binding cookie) — the client never handles tokens.
export function OAuthCallbackRoute() {
  const { refresh } = useAuth();
  const navigate = useNavigate();
  useEffect(() => {
    let active = true;
    void refresh().then(() => {
      if (active) navigate("/connections", { replace: true });
    });
    return () => {
      active = false;
    };
  }, [refresh, navigate]);
  return <LoadingState label="Completing sign-in…" />;
}
