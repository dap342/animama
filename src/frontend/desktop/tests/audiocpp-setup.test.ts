import { describe, expect, it, vi } from "vitest";
import {
  AudiocppSetup,
  powershellQuote,
  shellQuote,
  startCommands,
  type AudiocppSetupRunner,
} from "../src/main-process/audiocpp/setup.js";

const FOLDER = "/Users/owner/audio models";
const SCAN = {
  schema_version: 1,
  config: "absent",
  config_matches: false,
  config_safe: true,
  default_backend: "metal",
  models: [
    {
      id: "pocket",
      file: "PocketTTS-GGUF/english/pocket-tts-english-q8_0.gguf",
      family: "pocket_tts",
      name: "PocketTTS",
      variant: "English",
      streaming: true,
    },
  ],
  skipped: [{ file: "mystery.gguf", reason: "unknown" }],
  truncated: false,
  pocket_packages: [
    {
      folder: "PocketTTS-GGUF/english",
      voices: { missing: ["eve"], unavailable: ["noah"] },
    },
  ],
};
const WRITTEN = {
  schema_version: 1,
  status: "written",
  config_path: `${FOLDER}/animama-tts.json`,
  port: 8091,
  models: ["pocket"],
};

function setup({
  picked = FOLDER as string | null,
  platform = "darwin" as NodeJS.Platform,
  reports = {} as Partial<Record<"scan" | "write" | "voices", unknown>>,
} = {}) {
  const run = vi.fn<AudiocppSetupRunner>(async (operation) =>
    JSON.stringify(
      reports[operation] ??
        (operation === "scan"
          ? SCAN
          : operation === "write"
            ? WRITTEN
            : {
                schema_version: 1,
                pocket_packages: [
                  {
                    folder: "PocketTTS-GGUF/english",
                    voices: { installed: ["eve"] },
                  },
                ],
              }),
    ),
  );
  const pickFolder = vi.fn(async () => picked);
  return {
    run,
    pickFolder,
    setup: new AudiocppSetup({ platform, pickFolder, run }),
  };
}

describe("audio.cpp config from a picked folder", () => {
  it("scans the folder the owner picked and returns only relative names", async () => {
    const { setup: subject, run } = setup();

    const scan = await subject.chooseFolder();

    expect(run).toHaveBeenCalledWith("scan", FOLDER, []);
    expect(scan).toEqual({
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
      ],
      skipped: [{ file: "mystery.gguf", reason: "unknown" }],
      truncated: false,
      pocketPackages: [
        {
          folder: "PocketTTS-GGUF/english",
          voices: { missing: ["eve"], unavailable: ["noah"] },
        },
      ],
    });
    expect(JSON.stringify(scan)).not.toContain("/Users/owner");
  });

  it("does nothing when the owner cancels the picker", async () => {
    const { setup: subject, run } = setup({ picked: null });

    await expect(subject.chooseFolder()).resolves.toEqual({ cancelled: true });
    expect(run).not.toHaveBeenCalled();
    await expect(
      subject.writeConfig({ backend: "metal", replace: false }),
    ).rejects.toThrow("audiocpp_folder_not_chosen");
  });

  it("writes into the chosen folder with the owner's backend, replacing only when asked", async () => {
    const { setup: subject, run } = setup();
    await subject.chooseFolder();

    const result = await subject.writeConfig({
      backend: "metal",
      replace: false,
    });
    await subject.writeConfig({ backend: "vulkan", replace: true });

    expect(run).toHaveBeenNthCalledWith(2, "write", FOLDER, [
      "--backend",
      "metal",
    ]);
    expect(run).toHaveBeenNthCalledWith(3, "write", FOLDER, [
      "--backend",
      "vulkan",
      "--replace",
    ]);
    expect(result).toEqual({
      status: "written",
      port: 8091,
      models: ["pocket"],
      commands: {
        shell: `audiocpp_server --config '${FOLDER}/animama-tts.json' --no-ui`,
      },
    });
  });

  it("reports an existing config so the owner can be asked", async () => {
    const { setup: subject } = setup({
      reports: { write: { schema_version: 1, status: "exists" } },
    });
    await subject.chooseFolder();

    await expect(
      subject.writeConfig({ backend: "metal", replace: false }),
    ).resolves.toEqual({ status: "exists" });
  });

  it("copies voices into the chosen folder, replacing different files only when asked", async () => {
    const { setup: subject, run } = setup();
    await subject.chooseFolder();

    const result = await subject.installVoices({ replace: false });
    await subject.installVoices({ replace: true });

    expect(run).toHaveBeenNthCalledWith(2, "voices", FOLDER, []);
    expect(run).toHaveBeenNthCalledWith(3, "voices", FOLDER, ["--replace"]);
    expect(result).toEqual({
      pocketPackages: [
        { folder: "PocketTTS-GGUF/english", voices: { installed: ["eve"] } },
      ],
    });
  });

  it("turns the command's error code into the thrown code", async () => {
    const { setup: subject } = setup({
      reports: { scan: { schema_version: 1, error: "folder_invalid" } },
    });

    await expect(subject.chooseFolder()).rejects.toThrow("folder_invalid");
    // A folder that did not scan is never written to.
    await expect(subject.installVoices({ replace: false })).rejects.toThrow(
      "audiocpp_folder_not_chosen",
    );
  });

  it.each([
    [
      "an absolute file",
      { ...SCAN, skipped: [{ file: "/etc/passwd", reason: "unknown" }] },
    ],
    [
      "a parent path",
      { ...SCAN, skipped: [{ file: "../x.gguf", reason: "unknown" }] },
    ],
    [
      "a drive path",
      { ...SCAN, skipped: [{ file: "C:/x.gguf", reason: "unknown" }] },
    ],
    [
      "an unknown reason",
      { ...SCAN, skipped: [{ file: "x.gguf", reason: "odd" }] },
    ],
    [
      "a bad voice ID",
      {
        ...SCAN,
        pocket_packages: [{ folder: "p", voices: { missing: ["../eve"] } }],
      },
    ],
    [
      "an unknown state",
      { ...SCAN, pocket_packages: [{ folder: "p", voices: { odd: ["eve"] } }] },
    ],
    ["another schema", { ...SCAN, schema_version: 2 }],
  ])("refuses a report with %s", async (_label, report) => {
    const { setup: subject } = setup({ reports: { scan: report } });

    await expect(subject.chooseFolder()).rejects.toThrow(
      "audiocpp_setup_report_invalid",
    );
  });

  it("keeps a POSIX file name with a backslash, which is only shown", async () => {
    const { setup: subject } = setup({
      reports: {
        scan: {
          ...SCAN,
          skipped: [{ file: "odd\\name.gguf", reason: "unknown" }],
        },
      },
    });

    await expect(subject.chooseFolder()).resolves.toMatchObject({
      skipped: [{ file: "odd\\name.gguf", reason: "unknown" }],
    });
  });

  it("refuses a written report naming 8080, a port out of range or a relative config path", async () => {
    for (const write of [
      { ...WRITTEN, port: 8080 },
      { ...WRITTEN, config_path: "animama-tts.json" },
      { ...WRITTEN, port: 70000 },
    ]) {
      const { setup: subject } = setup({ reports: { write } });
      await subject.chooseFolder();
      await expect(
        subject.writeConfig({ backend: "metal", replace: false }),
      ).rejects.toThrow("audiocpp_setup_report_invalid");
    }
  });

  it.each([
    null,
    "metal",
    { backend: "opencl", replace: false },
    { backend: "metal", replace: "yes" },
    { backend: "metal", replace: false, folder: "/tmp" },
    { backend: "metal" },
  ])(
    "refuses the write request %j before running anything",
    async (request) => {
      const { setup: subject, run } = setup();
      await subject.chooseFolder();

      await expect(subject.writeConfig(request)).rejects.toThrow(
        "ipc_arguments_invalid",
      );
      expect(run).toHaveBeenCalledOnce();
    },
  );

  it("runs one step at a time", async () => {
    let release: () => void = () => undefined;
    const run = vi.fn<AudiocppSetupRunner>(
      () =>
        new Promise((resolve) => {
          release = () => resolve(JSON.stringify(SCAN));
        }),
    );
    const subject = new AudiocppSetup({
      platform: "darwin",
      pickFolder: async () => FOLDER,
      run,
    });

    const first = subject.chooseFolder();
    await expect(subject.chooseFolder()).rejects.toThrow("audiocpp_setup_busy");
    await vi.waitFor(() => expect(run).toHaveBeenCalledOnce());
    release();
    await expect(first).resolves.toMatchObject({ cancelled: false });
  });

  it("offers Metal on macOS and asks elsewhere", () => {
    expect(setup({ platform: "darwin" }).setup.status()).toEqual({
      available: true,
      defaultBackend: "metal",
    });
    expect(setup({ platform: "win32" }).setup.status()).toEqual({
      available: true,
      defaultBackend: null,
    });
  });
});

describe("start commands", () => {
  it("quotes a POSIX path only when it needs it", () => {
    expect(shellQuote("/opt/models/animama-tts.json")).toBe(
      "/opt/models/animama-tts.json",
    );
    expect(shellQuote("/Users/o'neil/my models/animama-tts.json")).toBe(
      `'/Users/o'\\''neil/my models/animama-tts.json'`,
    );
  });

  it("adds the PowerShell form on Windows", () => {
    expect(
      startCommands(
        "win32",
        "C:\\Users\\Owner\\audio models\\animama-tts.json",
      ),
    ).toEqual({
      shell:
        'audiocpp_server --config "C:\\Users\\Owner\\audio models\\animama-tts.json" --no-ui',
      powershell:
        "& .\\audiocpp_server.exe --config 'C:\\Users\\Owner\\audio models\\animama-tts.json' --no-ui",
    });
  });

  it("doubles every quote PowerShell reads, so a folder name cannot end the string", () => {
    expect(powershellQuote("C:\\Ray’s models\\animama-tts.json")).toBe(
      "'C:\\Ray’’s models\\animama-tts.json'",
    );
    expect(powershellQuote("x’; calc; ‘'‚‛")).toBe("'x’’; calc; ‘‘''‚‚‛‛'");
  });
});
