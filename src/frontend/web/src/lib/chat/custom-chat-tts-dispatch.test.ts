import { describe, expect, it } from "vitest";

import { buildCustomChatTtsDispatchOptions } from "./custom-chat-tts-dispatch";

describe("buildCustomChatTtsDispatchOptions", () => {
  it("asks the server to speak each sentence with the custom voice server", () => {
    expect(buildCustomChatTtsDispatchOptions()).toEqual({
      enabled: true,
      provider: "custom_tts",
      transport: "auto",
      language_code: null,
      model_id: null,
      finalized_chunking: "sentence",
    });
  });
});
