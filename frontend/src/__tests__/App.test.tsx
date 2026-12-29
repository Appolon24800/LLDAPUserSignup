import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, validateCode, register } from "../api";

vi.mock("../api", () => ({
  ApiError: class extends Error {
    code: string;
    fieldErrors?: Record<string, string>;
    status?: number;
    redirectUrl?: string;
    constructor(
      code: string,
      status?: number,
      fieldErrors?: Record<string, string>,
      redirectUrl?: string,
    ) {
      super(code);
      this.code = code;
      this.status = status;
      this.fieldErrors = fieldErrors;
      this.redirectUrl = redirectUrl;
    }
  },
  validateCode: vi.fn(),
  register: vi.fn(),
}));

const mockedValidate = vi.mocked(validateCode);
const mockedRegister = vi.mocked(register);

function setUrl(query: string) {
  window.history.replaceState({}, "", query);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("invitation code handling", () => {
  it("shows an error when no code is in the URL", async () => {
    setUrl("/register");
    render(<App />);
    expect(await screen.findByText(/No invitation code/i)).toBeInTheDocument();
    expect(mockedValidate).not.toHaveBeenCalled();
  });

  it("shows an error for an unknown code", async () => {
    setUrl("/register?code=unknown");
    mockedValidate.mockRejectedValue(new ApiError("invalid_code", 400));
    render(<App />);
    expect(await screen.findByText(/unknown/i)).toBeInTheDocument();
  });

  it("shows an expiry message for an expired code", async () => {
    setUrl("/register?code=old");
    mockedValidate.mockRejectedValue(new ApiError("code_expired", 400));
    render(<App />);
    expect(await screen.findByText(/expired/i)).toBeInTheDocument();
  });

  it("sends the owner of a used invitation to the login page", async () => {
    setUrl("/register?code=used");
    mockedValidate.mockRejectedValue(
      new ApiError("code_used", 400, undefined, "https://portal.example.com/"),
    );
    render(<App />);
    expect(await screen.findByText("Invitation already used")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute(
      "href",
      "https://portal.example.com/",
    );
  });

  it("proceeds to the identity step with a valid code", async () => {
    setUrl("/register?code=good");
    mockedValidate.mockResolvedValue({ valid: true, expires_at: "2030-01-01T00:00:00Z" });
    render(<App />);
    expect(await screen.findByLabelText(/username/i)).toBeInTheDocument();
    expect(mockedValidate).toHaveBeenCalledWith("good");
  });
});

async function fillIdentity() {
  // Full name auto-fills the username suggestion.
  await userEvent.type(await screen.findByLabelText(/full name/i), "Alice Smith");
  expect(screen.getByLabelText(/^username/i)).toHaveValue("alice_smith");
  await userEvent.type(screen.getByLabelText(/email/i), "alice@example.com");
}

describe("wizard flow", () => {
  beforeEach(() => {
    setUrl("/register?code=good");
    mockedValidate.mockResolvedValue({ valid: true, expires_at: "2030-01-01T00:00:00Z" });
  });

  it("next is disabled until all identity fields are valid", async () => {
    render(<App />);
    const next = await screen.findByRole("button", { name: /continue/i });
    expect(next).toBeDisabled();
    await fillIdentity();
    await waitFor(() => expect(next).toBeEnabled());
  });

  it("walks identity -> password -> photo -> success", async () => {
    mockedRegister.mockResolvedValue({ username: "alice", passkeyUrl: "" });
    render(<App />);
    await fillIdentity();
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    const passwordField = await screen.findByLabelText(/^password/i);
    const confirmField = screen.getByLabelText(/confirm password/i);
    const next = screen.getByRole("button", { name: /continue/i });
    expect(next).toBeDisabled();
    await userEvent.type(passwordField, "Phrase-Harbor7-Velvet");
    expect(screen.getByTestId("status-valid")).toBeInTheDocument();
    await userEvent.type(confirmField, "Phrase-Harbor7-Velvet");
    await waitFor(() => expect(next).toBeEnabled());
    await userEvent.click(next);

    // Photo step: skip with the dedicated action
    const submit = await screen.findByRole("button", { name: /create my account/i });
    await userEvent.click(submit);

    expect(await screen.findByText(/Account created/i)).toBeInTheDocument();
    expect(screen.getByText(/alice/i)).toBeInTheDocument();
    expect(mockedRegister).toHaveBeenCalledTimes(1);
    const [form, photo] = mockedRegister.mock.calls[0];
    expect(form.code).toBe("good");
    expect(form.username).toBe("alice_smith");
    expect(form.fullName).toBe("Alice Smith");
    expect(form.password).toBe("Phrase-Harbor7-Velvet");
    expect(photo).toBeFalsy();
  });

  it("suggests a username from the full name and respects manual edits", async () => {
    render(<App />);
    const fullName = await screen.findByLabelText(/full name/i);
    await userEvent.type(fullName, "Éloi Fontaine");
    const username = screen.getByLabelText(/^username/i);
    expect(username).toHaveValue("eloi_fontaine");

    // Manual entry wins and later name edits must not clobber it.
    await userEvent.clear(username);
    await userEvent.type(username, "custom-user");
    await userEvent.type(fullName, " Jr");
    expect(username).toHaveValue("custom-user");

    // Clearing the username hands control back to the suggestion.
    await userEvent.clear(username);
    await userEvent.type(fullName, ".");
    expect(username).toHaveValue("eloi_fontaine_jr");
  });

  async function finishWizard() {
    render(<App />);
    await fillIdentity();
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.type(await screen.findByLabelText(/^password/i), "Phrase-Harbor7-Velvet");
    await userEvent.type(screen.getByLabelText(/confirm password/i), "Phrase-Harbor7-Velvet");
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.click(await screen.findByRole("button", { name: /create my account/i }));
  }

  it("ends on the username, the passkey setup and the login video", async () => {
    mockedValidate.mockResolvedValue({
      valid: true,
      platform_name: "Acme",
      redirect_url: "https://portal.example.com/",
      login_video_url: "/signup/assets/help/login-{lang}.mp4",
    });
    mockedRegister.mockResolvedValue({
      username: "alice_smith",
      passkeyUrl: "https://id.example.com/lc/ABC",
    });
    await finishWizard();

    expect(await screen.findByText("Acme account created")).toBeInTheDocument();
    expect(screen.getByText("alice_smith")).toBeInTheDocument();
    expect(screen.queryByText(/Alice Smith/)).toBeNull();
    expect(screen.getByRole("link", { name: /face id/i })).toHaveAttribute(
      "href",
      "https://id.example.com/lc/ABC",
    );
    expect(screen.getByRole("link", { name: "Later" })).toHaveAttribute(
      "href",
      "https://portal.example.com/",
    );
    // Back from the passkey page, the way on is the main button.
    await userEvent.click(screen.getByRole("link", { name: /face id/i }));
    expect(screen.getByRole("link", { name: "Continue" })).toHaveClass("primary");
    expect(screen.queryByRole("link", { name: "Later" })).toBeNull();

    expect(document.querySelector("video")).toHaveAttribute(
      "src",
      "/signup/assets/help/login-en.mp4#t=0.1",
    );

    // setup() keeps its clipboard stub in place after the click.
    await userEvent.setup().click(screen.getByRole("button", { name: "Copy username" }));
    expect(await navigator.clipboard.readText()).toBe("alice_smith");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("offers only the platform link when there is no passkey link or video", async () => {
    mockedValidate.mockResolvedValue({ valid: true, redirect_url: "https://portal.example.com/" });
    mockedRegister.mockResolvedValue({ username: "alice_smith", passkeyUrl: "" });
    await finishWizard();

    expect(await screen.findByRole("link", { name: "Continue" })).toHaveAttribute(
      "href",
      "https://portal.example.com/",
    );
    expect(screen.queryByRole("link", { name: /face id/i })).toBeNull();
    expect(document.querySelector("video")).toBeNull();
  });

  it("shows a failure screen with a translated error", async () => {
    mockedRegister.mockRejectedValue(new ApiError("ldap_error", 502));
    render(<App />);
    await fillIdentity();
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.type(await screen.findByLabelText(/^password/i), "Phrase-Harbor7-Velvet");
    await userEvent.type(screen.getByLabelText(/confirm password/i), "Phrase-Harbor7-Velvet");
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.click(await screen.findByRole("button", { name: /create my account/i }));

    expect(await screen.findByText(/temporarily unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("surfaces server field errors back on the identity step", async () => {
    mockedRegister.mockRejectedValue(
      new ApiError("username_taken", 409, { username: "taken" }),
    );
    render(<App />);
    await fillIdentity();
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.type(await screen.findByLabelText(/^password/i), "Phrase-Harbor7-Velvet");
    await userEvent.type(screen.getByLabelText(/confirm password/i), "Phrase-Harbor7-Velvet");
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await userEvent.click(await screen.findByRole("button", { name: /create my account/i }));

    expect(await screen.findByText(/already taken/i)).toBeInTheDocument();
  });
});

describe("i18n", () => {
  it("renders English by default and French when the language changes", async () => {
    setUrl("/register?code=good");
    mockedValidate.mockResolvedValue({ valid: true });
    render(<App />);
    expect(await screen.findByText("Create your account")).toBeInTheDocument();
    // No manual switcher: language follows the browser (detector config).
    expect(screen.queryByRole("button", { name: "FR" })).toBeNull();

    const i18n = (await import("../i18n")).default;
    await act(async () => {
      await i18n.changeLanguage("fr");
    });
    expect(await screen.findByText("Créez votre compte")).toBeInTheDocument();
    await act(async () => {
      await i18n.changeLanguage("en");
    });
    expect(await screen.findByText("Create your account")).toBeInTheDocument();
  });
});
