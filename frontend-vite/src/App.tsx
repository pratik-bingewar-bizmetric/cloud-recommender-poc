import { BrowserRouter, useInRouterContext } from "react-router-dom";
import { AuthProvider } from "./context/AuthContext";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppRoutes } from "./routes/AppRoutes";

export function App() {
  const isInsideRouter = useInRouterContext();

  const content = (
    <AuthProvider>
      <ErrorBoundary>
        <AppRoutes />
      </ErrorBoundary>
    </AuthProvider>
  );

  if (isInsideRouter) {
    return content;
  }

  return <BrowserRouter>{content}</BrowserRouter>;
}