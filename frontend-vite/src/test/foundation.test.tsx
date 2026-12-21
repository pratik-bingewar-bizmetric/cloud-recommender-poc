import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { NotFoundPage } from "../pages/NotFoundPage";
import { ErrorState } from "../components/ErrorState";

describe("foundation UI", () => {
  it("renders the not-found page with a home link", () => {
    render(
      <MemoryRouter>
        <NotFoundPage />
      </MemoryRouter>,
    );
    expect(screen.getByText("Page not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /back to home/i })).toBeInTheDocument();
  });

  it("renders an error state with a retry action", () => {
    let retried = false;
    render(<ErrorState onRetry={() => (retried = true)} />);
    const button = screen.getByRole("button", { name: /try again/i });
    button.click();
    expect(retried).toBe(true);
  });
});
