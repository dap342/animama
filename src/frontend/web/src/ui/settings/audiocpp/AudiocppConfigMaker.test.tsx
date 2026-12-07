// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AudiocppFolderScan,
  AudiocppSetupBridge,
} from "../../../../../shared/desktop-runtime";

import { AudiocppConfigMaker } from "./AudiocppConfigMaker";
import { audiocppSetupErrorCode, voicesByState } from "./audiocpp-folder";

const fixture = vi.hoisted(() => ({
  platform: "desktop" as "desktop" | "web",
  windowRole: "main",
  bridge: null as AudiocppSetupBridge | null,
  toast: { error: vi.fn(), success: vi.fn() },
}));

vi.mock("@/platform/RuntimePlatformProvider", () => ({
  useRuntimePlatform: () =>
    fixture.platform === "desktop"
      ? {
          kind: "desktop",
          isDesktop: true,
          desktopBridge: {
            windowRole: fixture.windowRole,
            audiocppSetup: fixture.bridge ?? undefined,
          },
        }
      : { kind: "web", isDesktop: false },
}));
vi.mock("sonner", () => ({ toast: fixture.toast }));
// The confirmation is its own tested component; here it is its title and button.
vi.mock("@/ui/components/confirm-delete-dialog", () => ({
  ConfirmDeleteDialog: ({
    open,
    title,
    confirmLabel,
    onConfirm,
  }: {
    open: boolean;
    title: string;
    confirmLabel: string;
    onConfirm: () => void;
  }) =>
    open ? (
      <div role="dialog" aria-label={title}>
        <button type="button" onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    ) : null,
}));
// A native stand-in for the Radix select, which happy-dom cannot open.
vi.mock("@/ui/components/select", () => ({
  Select: ({
    value,
    onValueChange,
    children,
  }: {
    value: string;
    onValueChange: (value: string) => void;
    children: ReactNode;
  }) => (
    <select
      aria-label="Backend"
      value={value}
      onChange={(event) => onValueChange(event.target.value)}
    >
      {children}
    </select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: ReactNode }) => (
    <option value={value}>{children}</option>
  ),
}));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const SCAN: AudiocppFolderScan = {
  cancelled: false,
  folderName: "audio models",
  config: "absent",
  configMatches: false,
  configSafe: true,
  models: [
    {
      id: "pocket",
      file: "PocketTTS-GGUF/english/pocket-tts-english-q8_0.gguf",
      name: "PocketTTS",
      variant: "English",
    },
    {
      id: "qwen3-1.7b-customvoice",
      file: "Qwen3/qwen3-tts-12hz-1.7b-customvoice-q8_0.gguf",
      name: "Qwen3-TTS",
      variant: "1.7B CustomVoice",
    },
  ],
  skipped: [{ file: "mystery.gguf", reason: "unknown" }],
  truncated: false,
  pocketPackages: [
    {
      folder: "PocketTTS-GGUF/english",
      voices: { missing: ["eve", "michael"], unavailable: ["noah"] },
    },
  ],
};

let root: Root | null = null;
const onAddress = vi.fn();

function bridge(overrides: Partial<AudiocppSetupBridge> = {}) {
  return {
    status: vi.fn(async () => ({
      available: true as const,
      defaultBackend: "metal" as const,
    })),
    chooseFolder: vi.fn(async () => SCAN),
    writeConfig: vi.fn(async () => ({
      status: "written" as const,
      port: 8091,
      models: ["pocket", "qwen3-1.7b-customvoice"],
      commands: {
        shell: "audiocpp_server --config '/m/animama-tts.json' --no-ui",
      },
    })),
    installVoices: vi.fn(async () => ({
      pocketPackages: [
        {
          folder: "PocketTTS-GGUF/english",
          voices: { installed: ["eve", "michael"], unavailable: ["noah"] },
        },
      ],
    })),
    ...overrides,
  } satisfies AudiocppSetupBridge;
}

async function render() {
  const host = document.createElement("div");
  document.body.append(host);
  await act(async () => {
    root = createRoot(host);
    root.render(<AudiocppConfigMaker disabled={false} onAddress={onAddress} />);
  });
}
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].find(
    (item) =>
      item.textContent === name || item.getAttribute("aria-label") === name,
  );
async function click(name: string) {
  const target = button(name);
  expect(target, name).toBeDefined();
  await act(async () => target!.click());
}

beforeEach(() => {
  fixture.platform = "desktop";
  fixture.windowRole = "main";
  fixture.bridge = bridge();
  onAddress.mockReset();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn(async () => undefined) },
  });
});
afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.replaceChildren();
});

describe("Make a config", () => {
  it("shows nothing on the web, in other windows or without the embedded runtime", async () => {
    fixture.platform = "web";
    await render();
    expect(text()).toBe("");
    act(() => root?.unmount());

    fixture.platform = "desktop";
    fixture.windowRole = "pip";
    await render();
    expect(text()).toBe("");
    act(() => root?.unmount());

    fixture.windowRole = "main";
    fixture.bridge = bridge({
      status: vi.fn(async () => ({ available: false as const })),
    });
    await render();
    expect(text()).toBe("");
  });

  it("lists the folder's models, writes the config and fills the address without saving", async () => {
    await render();
    await click("Make a config…");

    expect(text()).toContain("Models in audio models");
    expect(text()).toContain("Qwen3-TTS (1.7B CustomVoice)");
    expect(text()).toContain("Left out, not recognized: mystery.gguf");
    await click("Write config");

    expect(fixture.bridge!.writeConfig).toHaveBeenCalledWith({
      backend: "metal",
      replace: false,
    });
    expect(text()).toContain("Config written for port 8091");
    expect(text()).toContain(
      "audiocpp_server --config '/m/animama-tts.json' --no-ui",
    );
    expect(onAddress).toHaveBeenCalledWith("http://127.0.0.1:8091");
    await click("Copy command");
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
      "audiocpp_server --config '/m/animama-tts.json' --no-ui",
    );
  });

  it("asks before replacing an existing config", async () => {
    fixture.bridge = bridge({
      chooseFolder: vi.fn(async () => ({
        ...SCAN,
        config: "present" as const,
      })),
    });
    await render();
    await click("Make a config…");

    expect(text()).toContain("This folder already has an animama-tts.json.");
    await click("Replace config…");
    expect(fixture.bridge!.writeConfig).not.toHaveBeenCalled();
    await click("Replace");

    expect(fixture.bridge!.writeConfig).toHaveBeenCalledWith({
      backend: "metal",
      replace: true,
    });
  });

  it("asks when a config appeared after the scan", async () => {
    const writeConfig = vi
      .fn<AudiocppSetupBridge["writeConfig"]>()
      .mockResolvedValueOnce({ status: "exists" })
      .mockResolvedValueOnce({
        status: "replaced",
        port: 8092,
        models: ["pocket"],
        commands: { shell: "audiocpp_server --config x --no-ui" },
      });
    fixture.bridge = bridge({ writeConfig });
    await render();
    await click("Make a config…");
    await click("Write config");

    expect(onAddress).not.toHaveBeenCalled();
    await click("Replace");
    expect(writeConfig).toHaveBeenLastCalledWith({
      backend: "metal",
      replace: true,
    });
    expect(onAddress).toHaveBeenCalledWith("http://127.0.0.1:8092");
  });

  it("asks for the backend off macOS", async () => {
    fixture.bridge = bridge({
      status: vi.fn(async () => ({
        available: true as const,
        defaultBackend: null,
      })),
    });
    await render();
    await click("Make a config…");
    const select = document.querySelector<HTMLSelectElement>(
      'select[aria-label="Backend"]',
    )!;
    await act(async () => {
      select.value = "vulkan";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await click("Write config");

    expect(fixture.bridge!.writeConfig).toHaveBeenCalledWith({
      backend: "vulkan",
      replace: false,
    });
  });

  it("copies the Pocket voices and asks before replacing different files", async () => {
    const installVoices = vi
      .fn<AudiocppSetupBridge["installVoices"]>()
      .mockResolvedValueOnce({
        pocketPackages: [
          {
            folder: "PocketTTS-GGUF/english",
            voices: { installed: ["michael"], different: ["eve"] },
          },
        ],
      })
      .mockResolvedValueOnce({
        pocketPackages: [
          {
            folder: "PocketTTS-GGUF/english",
            voices: { replaced: ["eve"], present: ["michael"] },
          },
        ],
      });
    fixture.bridge = bridge({ installVoices });
    await render();
    await click("Make a config…");

    expect(text()).toContain("2 voices are not on the server yet.");
    expect(text()).toContain("1 voice is not downloaded in Animama");
    await click("Copy Pocket voices");
    expect(installVoices).toHaveBeenCalledWith({ replace: false });
    expect(text()).toContain("Copied 1 voice.");
    expect(text()).toContain("Different from Animama's, left in place: Eve");

    await click("Replace different files…");
    expect(installVoices).toHaveBeenCalledOnce();
    await click("Replace");
    expect(installVoices).toHaveBeenLastCalledWith({ replace: true });
    expect(text()).toContain("Replaced: Eve");
    // A voice Animama lacks would stay different, so the offer is made once.
    expect(button("Replace different files…")).toBeUndefined();
  });

  it("words a failure from its code", async () => {
    fixture.bridge = bridge({
      chooseFolder: vi.fn(async () => {
        throw new Error(
          "Error invoking remote method 'animama:audiocpp-setup:choose-folder': Error: no_models",
        );
      }),
    });
    await render();
    await click("Make a config…");

    expect(text()).toContain(
      "Animama recognizes none of the models in this folder.",
    );
  });
});

describe("Make a config: voice sources", () => {
  it("says when Animama could not read its own voices", async () => {
    fixture.bridge = bridge({
      chooseFolder: vi.fn(async () => ({
        ...SCAN,
        pocketPackages: [
          {
            folder: "PocketTTS-GGUF/english",
            voices: {},
            error: "runtime_invalid",
          },
        ],
      })),
    });
    await render();
    await click("Make a config…");

    expect(text()).toContain(
      "Animama could not read its own Pocket voices, so none were copied.",
    );
    expect(text()).not.toContain("Animama could not make the config.");
  });
});

describe("helpers", () => {
  it("reads the code at the end of an IPC rejection", () => {
    expect(
      audiocppSetupErrorCode(
        new Error("Error invoking remote method 'x': Error: folder_invalid"),
      ),
    ).toBe("folder_invalid");
    expect(audiocppSetupErrorCode(new Error("Something odd!"))).toBeNull();
  });

  it("joins voices across Pocket packages", () => {
    expect(
      voicesByState([
        { folder: "a", voices: { missing: ["eve"] } },
        { folder: "b", voices: { missing: ["noah"], present: ["eve"] } },
      ]),
    ).toEqual({ missing: ["eve", "noah"], present: ["eve"] });
  });
});
