import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { UploadDialog } from "./components/UploadDialog";
import { resetRuntimeConfigCache } from "./config";

describe("App runtime config and auth gate", () => {
  afterEach(() => {
    resetRuntimeConfigCache();
    vi.restoreAllMocks();
  });

  it("loads runtime /config.json and renders Cognito sign-in screen", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          apiBaseUrl: "https://api.example.com",
          awsRegion: "us-east-1",
          cognitoUserPoolId: "us-east-1_TestPool",
          cognitoClientId: "testclient123",
          maxImageBytes: 10485760,
          maxBatchFiles: 10,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Sign in to Image Studio")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Sign In" })).toBeEnabled();
  });

  it("shows configuration warning when Cognito IDs are empty", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          apiBaseUrl: "https://api.example.com",
          awsRegion: "us-east-1",
          cognitoUserPoolId: "",
          cognitoClientId: "",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/Cognito configuration is not populated/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Sign In" })).toBeDisabled();
  });
});

describe("UploadDialog pipeline checkboxes", () => {
  it("keeps Thumbnail Resize mandatory and toggles Black & White and Compress Image", () => {
    render(
      <UploadDialog
        config={{
          apiBaseUrl: "https://api.example.com",
          awsRegion: "us-east-1",
          cognitoUserPoolId: "pool",
          cognitoClientId: "client",
          maxImageBytes: 10485760,
          maxBatchFiles: 10,
        }}
        idToken="fake-token"
        onUploadBatchCompleted={vi.fn()}
      />,
    );

    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[0]).toBeDisabled();

    expect(screen.queryByText("Black & White", { selector: ".pipeline-node" })).not.toBeInTheDocument();

    fireEvent.click(checkboxes[1]);
    fireEvent.click(checkboxes[2]);

    expect(screen.getByText("Black & White", { selector: ".pipeline-node" })).toBeInTheDocument();
    expect(screen.getByText("Compress PNG", { selector: ".pipeline-node" })).toBeInTheDocument();
    expect(screen.getByText("Thumbnail 256×256 PNG", { selector: ".pipeline-node" })).toBeInTheDocument();
  });
});
