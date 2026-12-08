import { renderToStaticMarkup } from "@/test/runtime-markup";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AnimaVoicesEditor } from "./VoiceLoadoutSection";

type SelectProps = {
  value?: string;
  onValueChange?: (value: string) => void;
  disabled?: boolean;
  children?: unknown;
};

const fixtures = vi.hoisted(() => ({
  update: vi.fn(async () => undefined),
  selects: [] as SelectProps[],
  items: [] as string[],
  customCapability: null as null | { voices: string[]; default_voice: string },
  animaSpeech: {} as Record<string, unknown>,
}));

// The select's own behaviour is covered by its tests; this checks what the
// loadout hands the custom voice server: its voices, the effective selection
// and where a chosen voice is saved. Every select part is stubbed, so the
// Radix context never enters the picture.
vi.mock("@/ui/components/select", () => ({
  Select: (props: SelectProps) => {
    fixtures.selects.push(props);
    return (props.children ?? null) as never;
  },
  SelectTrigger: (props: { children?: unknown }) =>
    (props.children ?? null) as never,
  SelectContent: (props: { children?: unknown }) =>
    (props.children ?? null) as never,
  SelectValue: () => null,
  SelectItem: (props: { value: string }) => {
    fixtures.items.push(props.value);
    return null;
  },
}));
vi.mock("@/query/hooks/useAnimaLoadout", () => ({
  useAnimaLoadout: () => ({
    data: { revision: 1, voice_source: null },
    isError: false,
  }),
}));
vi.mock("@/query/hooks/useVoiceClones", () => ({
  useVoiceClones: () => ({ data: [], isPending: false, isError: false }),
}));
vi.mock("@/query/mutations/useVoiceSelection", () => ({
  useVoiceSelection: () => ({ mutateAsync: vi.fn() }),
}));
vi.mock("@/query/hooks/useRuntimeCapabilities", () => ({
  useRuntimeCapabilities: () => ({
    data: fixtures.customCapability
      ? { custom_tts: fixtures.customCapability }
      : {},
  }),
}));
vi.mock("@/ui/settings/SettingsProvider", () => ({
  useSettings: () => ({
    animaId: "anima-1",
    effectivePreferences: {
      speech: { tts_enabled: true, tts_provider: "custom_tts" },
    },
    animaPreferences: { speech: fixtures.animaSpeech },
    updateAnimaPreferences: fixtures.update,
    isLoading: false,
    isUpdating: false,
  }),
}));
vi.mock("@/hooks/usePocketTtsRuntime", () => ({
  usePocketTtsRuntime: () => ({
    hasCustomVoice: false,
    isEncodingVoice: false,
  }),
}));
vi.mock("@/query/hooks/useModelDownloadsEnded", () => ({
  useModelDownloadsEnded: () => false,
}));
vi.mock("@/hooks/usePocketVoiceDownloads", () => ({
  usePocketVoiceDownloads: () => ({
    availability: () => null,
    install: vi.fn(),
    operatorManaged: false,
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

describe("Custom voice-server choice", () => {
  beforeEach(() => {
    fixtures.update.mockClear();
    fixtures.selects.length = 0;
    fixtures.items.length = 0;
    fixtures.customCapability = {
      voices: ["voice1", "voice2"],
      default_voice: "voice1",
    };
    fixtures.animaSpeech = { custom_tts: { voice: "voice1" } };
  });

  /** The voice select: the last one the loadout renders. */
  function renderVoiceSelect(): SelectProps {
    renderToStaticMarkup(<AnimaVoicesEditor />);
    const select = fixtures.selects.at(-1);
    if (!select?.onValueChange)
      throw new Error("the custom voice select was not shown");
    return select;
  }

  it("lists the configured server's voices with the saved one selected", () => {
    const select = renderVoiceSelect();
    expect(fixtures.items).toContain("voice1");
    expect(fixtures.items).toContain("voice2");
    expect(select.value).toBe("voice1");
  });

  it("shows the voice the backend will speak when the saved name is unknown", () => {
    fixtures.animaSpeech = { custom_tts: { voice: "NotAVoice" } };
    expect(renderVoiceSelect().value).toBe("voice1");
  });

  it("saves the chosen voice where the backend reads it", async () => {
    await renderVoiceSelect().onValueChange!("voice2");
    expect(fixtures.update).toHaveBeenCalledWith({
      speech: { custom_tts: { voice: "voice2" } },
    });
  });

  it("offers no custom voice server without the capability", () => {
    fixtures.customCapability = null;
    renderToStaticMarkup(<AnimaVoicesEditor />);
    expect(fixtures.items).not.toContain("voice1");
    expect(fixtures.items).not.toContain("custom_tts");
  });
});
