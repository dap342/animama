import { describe, expect, it } from "vitest";

import { chatTtsDispatchOptions } from "./chat-tts-dispatch";

describe("chatTtsDispatchOptions", () => {
  it.each(["pocket_tts", "browser"] as const)(
    "names the client voice %s so the prompt keeps the reply speakable",
    (provider) => {
      expect(
        chatTtsDispatchOptions({
          provider,
          elevenLabsModelId: null,
          geminiModelId: null,
        }),
      ).toEqual({ tts: { enabled: true, provider } });
    },
  );

  it("asks the server to speak ElevenLabs, Gemini and custom voice-server replies", () => {
    expect(
      chatTtsDispatchOptions({
        provider: "elevenlabs",
        elevenLabsModelId: "eleven_v4_turbo",
        geminiModelId: null,
      })?.tts,
    ).toMatchObject({
      enabled: true,
      provider: "elevenlabs",
      model_id: "eleven_v4_turbo",
    });
    expect(
      chatTtsDispatchOptions({
        provider: "gemini",
        elevenLabsModelId: null,
        geminiModelId: "gemini-3.8-flash-tts",
      })?.tts,
    ).toMatchObject({
      enabled: true,
      provider: "gemini",
      model_id: "gemini-3.8-flash-tts",
    });
    expect(
      chatTtsDispatchOptions({
        provider: "custom_tts",
        elevenLabsModelId: null,
        geminiModelId: null,
      })?.tts,
    ).toEqual({
      enabled: true,
      provider: "custom_tts",
      transport: "auto",
      language_code: null,
      model_id: null,
      finalized_chunking: "sentence",
    });
  });

  it("sends nothing while speech is off", () => {
    expect(
      chatTtsDispatchOptions({
        provider: null,
        elevenLabsModelId: null,
        geminiModelId: null,
      }),
    ).toBeUndefined();
  });
});
