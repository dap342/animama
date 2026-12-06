import type { PyAnimaTtsRunOptions } from "@/lib/content/catalogTypes";

/**
 * Builds the backend chat TTS intent for custom voice-server runs. The
 * server speaks each sentence as it is ready and pushes the audio in the
 * chat stream; it takes no model choice.
 */
export function buildCustomChatTtsDispatchOptions(): PyAnimaTtsRunOptions {
  return {
    enabled: true,
    provider: "custom_tts",
    transport: "auto",
    language_code: null,
    model_id: null,
    finalized_chunking: "sentence",
  };
}
