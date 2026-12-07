import path from "node:path";
import {
  audiocppBackends,
  type AudiocppBackend,
  type AudiocppConfigResult,
  type AudiocppFolderScan,
  type AudiocppPocketPackage,
  type AudiocppSetupStatus,
  type AudiocppVoiceState,
} from "../../../../shared/desktop-runtime.js";
import { RuntimeError } from "../runtime/errors.js";

/**
 * Make an audio.cpp server config in a models folder the owner picks
 * (spec #962 D22, plan P24/P25).
 *
 * The system's folder picker runs here, in main, and the chosen path stays
 * here: the frozen runtime's `audiocpp-setup` command gets it as an argument,
 * and the renderer receives only file names relative to that folder, the port
 * and the start commands (which name the config's path for the owner to copy).
 * Nothing sends the path to the backend or writes it to the log.
 */

/** Runs `animama-runtime audiocpp-setup <operation> --models-dir <folder> …` and returns its stdout. */
export type AudiocppSetupRunner = (
  operation: "scan" | "write" | "voices",
  folder: string,
  options: string[],
) => Promise<string>;

export type AudiocppSetupDependencies = {
  platform: NodeJS.Platform;
  /** The system's folder picker; `null` when the owner cancels. */
  pickFolder(): Promise<string | null>;
  run: AudiocppSetupRunner;
};

const VOICE_STATES: readonly AudiocppVoiceState[] = [
  "installed",
  "replaced",
  "present",
  "missing",
  "different",
  "failed",
  "refused",
  "unavailable",
];
const SKIP_REASONS = ["unknown", "ambiguous", "link", "language"] as const;
const MAX_ITEMS = 400;
// Display text only, never used as a path; long enough for deep model folders.
const MAX_TEXT = 4096;
const CODE = /^[a-z][a-z0-9_]{0,63}$/u;
const VOICE_ID = /^[a-z0-9][a-z0-9_]{0,63}$/u;
const MODEL_ID = /^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$/u;

function invalid(): never {
  throw new RuntimeError("audiocpp_setup_report_invalid");
}
function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : invalid();
}
function list(value: unknown): unknown[] {
  return Array.isArray(value) && value.length <= MAX_ITEMS ? value : invalid();
}
function text(value: unknown, pattern?: RegExp): string {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= MAX_TEXT &&
    !value.includes("\0") &&
    (!pattern || pattern.test(value))
    ? value
    : invalid();
}
/**
 * A path relative to the models folder: `/` separators, no `..`, never
 * absolute. A POSIX name may contain a backslash; Windows names arrive
 * with `/`.
 */
function relative(value: unknown): string {
  const file = text(value);
  return file.startsWith("/") ||
    /^[A-Za-z]:/u.test(file) ||
    file.split("/").some((part) => part === ".." || part === "")
    ? invalid()
    : file;
}

/** Parse the command's JSON; an `error` code becomes the thrown `RuntimeError`. */
function report(stdout: string): Record<string, unknown> {
  let parsed: unknown;
  try {
    parsed = JSON.parse(stdout);
  } catch {
    invalid();
  }
  const document = record(parsed);
  if (document.schema_version !== 1) invalid();
  if (document.error !== undefined)
    throw new RuntimeError(text(document.error, CODE));
  return document;
}

function pocketPackages(value: unknown): AudiocppPocketPackage[] {
  return list(value).map((item) => {
    const entry = record(item);
    const folder = relative(entry.folder);
    if (entry.error !== undefined)
      return { folder, voices: {}, error: text(entry.error, CODE) };
    const voices: AudiocppPocketPackage["voices"] = {};
    for (const [state, ids] of Object.entries(record(entry.voices))) {
      if (!VOICE_STATES.includes(state as AudiocppVoiceState)) invalid();
      voices[state as AudiocppVoiceState] = list(ids).map((id) =>
        text(id, VOICE_ID),
      );
    }
    return { folder, voices };
  });
}

/** Quote a path for a POSIX shell only when it needs it. */
export function shellQuote(value: string): string {
  return /^[\w./:@%+=,-]+$/u.test(value)
    ? value
    : `'${value.replaceAll("'", `'\\''`)}'`;
}
/**
 * Quote a path for PowerShell: single quotes, with every character PowerShell
 * reads as one (`'` and the curly U+2018–U+201B) doubled, as its own
 * `EscapeSingleQuotedStringContent` does, so a folder name cannot end the string.
 */
export function powershellQuote(value: string): string {
  return `'${value.replace(/['\u2018\u2019\u201A\u201B]/gu, "$&$&")}'`;
}
/** Quote a path for Windows' command line: double quotes, which a path cannot contain. */
function windowsQuote(value: string): string {
  return /^[\w.:\\-]+$/u.test(value) ? value : `"${value}"`;
}

/** The commands the owner copies to start their server with the config. */
export function startCommands(
  platform: NodeJS.Platform,
  configPath: string,
): { shell: string; powershell?: string } {
  if (platform === "win32")
    return {
      shell: `audiocpp_server --config ${windowsQuote(configPath)} --no-ui`,
      powershell: `& .\\audiocpp_server.exe --config ${powershellQuote(configPath)} --no-ui`,
    };
  return {
    shell: `audiocpp_server --config ${shellQuote(configPath)} --no-ui`,
  };
}

/** Validate a write request: exactly a known backend and a boolean. */
export function audiocppConfigRequest(value: unknown): {
  backend: AudiocppBackend;
  replace: boolean;
} {
  const request =
    value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  if (
    !request ||
    Object.keys(request).sort().join() !== "backend,replace" ||
    !audiocppBackends.includes(request.backend as AudiocppBackend) ||
    typeof request.replace !== "boolean"
  )
    throw new RuntimeError("ipc_arguments_invalid");
  return {
    backend: request.backend as AudiocppBackend,
    replace: request.replace,
  };
}
/** Validate a voice request: exactly a boolean. */
export function audiocppVoicesRequest(value: unknown): { replace: boolean } {
  const request =
    value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  if (
    !request ||
    Object.keys(request).join() !== "replace" ||
    typeof request.replace !== "boolean"
  )
    throw new RuntimeError("ipc_arguments_invalid");
  return { replace: request.replace };
}

export class AudiocppSetup {
  /** The folder the owner chose last; only main ever holds it. */
  private folder: string | null = null;
  private busy = false;
  constructor(private readonly dependencies: AudiocppSetupDependencies) {}

  status(): AudiocppSetupStatus {
    return {
      available: true,
      defaultBackend: this.dependencies.platform === "darwin" ? "metal" : null,
    };
  }

  /** Ask for a folder, then report what a config made from it would hold. */
  chooseFolder(): Promise<AudiocppFolderScan | { cancelled: true }> {
    return this.exclusive(async () => {
      const folder = await this.dependencies.pickFolder();
      if (!folder) return { cancelled: true };
      const scan = await this.scanFolder(folder);
      // Only a folder that scanned becomes the one later requests write into.
      this.folder = folder;
      return scan;
    });
  }

  /**
   * Scan a folder main holds, such as the server's models folder (D23). It
   * never becomes Make a config's folder, so the two flows cannot cross.
   */
  async scanFolder(folder: string): Promise<AudiocppFolderScan> {
    const document = report(await this.dependencies.run("scan", folder, []));
    const config = document.config;
    if (config !== "absent" && config !== "present" && config !== "refused")
      invalid();
    const scan: AudiocppFolderScan = {
      cancelled: false,
      folderName: path.basename(folder) || folder,
      config,
      configMatches:
        typeof document.config_matches === "boolean"
          ? document.config_matches
          : invalid(),
      configSafe:
        typeof document.config_safe === "boolean"
          ? document.config_safe
          : invalid(),
      models: list(document.models).map((item) => {
        const model = record(item);
        return {
          id: text(model.id, MODEL_ID),
          file: relative(model.file),
          name: text(model.name),
          variant: model.variant === null ? null : text(model.variant),
        };
      }),
      skipped: list(document.skipped).map((item) => {
        const skipped = record(item);
        const reason = skipped.reason;
        if (!SKIP_REASONS.includes(reason as (typeof SKIP_REASONS)[number]))
          invalid();
        return {
          file: relative(skipped.file),
          reason: reason as (typeof SKIP_REASONS)[number],
        };
      }),
      truncated:
        typeof document.truncated === "boolean"
          ? document.truncated
          : invalid(),
      pocketPackages: pocketPackages(document.pocket_packages),
    };
    return scan;
  }

  /** Write `animama-tts.json`; an existing one only with `replace`. */
  async writeConfig(request: unknown): Promise<AudiocppConfigResult> {
    const valid = audiocppConfigRequest(request);
    return this.exclusive(() => this.writeConfigIn(this.chosenFolder(), valid));
  }

  /** Write the config into a folder main holds (D23); validates like `writeConfig`. */
  async writeConfigIn(
    folder: string,
    request: unknown,
  ): Promise<AudiocppConfigResult> {
    const { backend, replace } = audiocppConfigRequest(request);
    const options = ["--backend", backend, ...(replace ? ["--replace"] : [])];
    const document = report(
      await this.dependencies.run("write", folder, options),
    );
    if (document.status === "exists") return { status: "exists" };
    if (document.status !== "written" && document.status !== "replaced")
      invalid();
    const port = document.port;
    if (
      !Number.isInteger(port) ||
      (port as number) < 1024 ||
      (port as number) > 65535 ||
      port === 8080
    )
      invalid();
    const configPath = text(document.config_path);
    if (!path.isAbsolute(configPath)) invalid();
    return {
      status: document.status,
      port: port as number,
      models: list(document.models).map((id) => text(id, MODEL_ID)),
      commands: startCommands(this.dependencies.platform, configPath),
    };
  }

  /** Copy Animama's Pocket voices beside each Pocket model; different files only with `replace`. */
  async installVoices(
    request: unknown,
  ): Promise<{ pocketPackages: AudiocppPocketPackage[] }> {
    const valid = audiocppVoicesRequest(request);
    return this.exclusive(() =>
      this.installVoicesIn(this.chosenFolder(), valid),
    );
  }

  /** Copy the Pocket voices into a folder main holds (D23); validates like `installVoices`. */
  async installVoicesIn(
    folder: string,
    request: unknown,
  ): Promise<{ pocketPackages: AudiocppPocketPackage[] }> {
    const { replace } = audiocppVoicesRequest(request);
    const document = report(
      await this.dependencies.run(
        "voices",
        folder,
        replace ? ["--replace"] : [],
      ),
    );
    return { pocketPackages: pocketPackages(document.pocket_packages) };
  }

  private chosenFolder(): string {
    if (!this.folder) throw new RuntimeError("audiocpp_folder_not_chosen");
    return this.folder;
  }

  /** One step at a time: a second request while one runs is refused, not queued. */
  private async exclusive<T>(operation: () => Promise<T>): Promise<T> {
    if (this.busy) throw new RuntimeError("audiocpp_setup_busy");
    this.busy = true;
    try {
      return await operation();
    } finally {
      this.busy = false;
    }
  }
}
