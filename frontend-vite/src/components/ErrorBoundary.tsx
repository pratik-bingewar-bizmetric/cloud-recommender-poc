import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";
import { ErrorState } from "./ErrorState";

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}
interface State {
  error: Error | null;
}

/** Top-level error boundary. Catches render errors so a module failure never blanks the whole app. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Sanitized console only; no PII, no secrets.
    console.error("ui_error_boundary", error.message, info.componentStack);
  }

  handleReset = (): void => this.setState({ error: null });

  render(): ReactNode {
    if (this.state.error) {
      return (
        this.props.fallback ?? (
          <ErrorState
            title="Something went wrong"
            message="An unexpected error occurred while rendering this view."
            onRetry={this.handleReset}
          />
        )
      );
    }
    return this.props.children;
  }
}
