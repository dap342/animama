import { useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";

import { pocketVoiceLabel } from "@/lib/speech/pocket/voice-groups";
import { useRuntimePlatform } from "@/platform/RuntimePlatformProvider";
import { Button } from "@/ui/components/button";
import { ConfirmDeleteDialog } from "@/ui/components/confirm-delete-dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/ui/components/select";
import type {
  AudiocppBackend,
  AudiocppConfigResult,
  AudiocppFolderScan,
  AudiocppPocketPackage,
  AudiocppSetupBridge,
  AudiocppVoiceState,
} from "../../../../../shared/desktop-runtime";

/** Backends the owner can pick off macOS, where Metal is the only one. */
const CHOOSABLE_BACKENDS = [
  "cpu",
  "vulkan",
  "cuda",
] as const satisfies readonly AudiocppBackend[];
const SKIP_REASONS = ["unknown", "ambiguous", "language", "link"] as const;
const ERROR_CODES = [
  "folder_invalid",
  "no_models",
  "config_refused",
  "config_write_failed",
  "no_free_port",
  "no_pocket_model",
  "embeddings_refused",
  "embeddings_write_failed",
  "audiocpp_folder_not_chosen",
] as const;

/**
 * The code at the end of a desktop IPC rejection
 * ("Error invoking remote method '…': Error: no_models").
 */
export function audiocppSetupErrorCode(error: unknown): string | null {
  const message = error instanceof Error ? error.message : String(error);
  return /([a-z][a-z0-9_]{0,63})\s*$/u.exec(message)?.[1] ?? null;
}

/** Voice IDs across every Pocket package, by state. */
export function voicesByState(
  packages: AudiocppPocketPackage[],
): Partial<Record<AudiocppVoiceState, string[]>> {
  const states: Partial<Record<AudiocppVoiceState, string[]>> = {};
  for (const item of packages)
    for (const [state, ids] of Object.entries(item.voices))
      states[state as AudiocppVoiceState] = [
        ...(states[state as AudiocppVoiceState] ?? []),
        ...(ids ?? []),
      ];
  return states;
}

/** The desktop main window's setup bridge, or `null` anywhere else. */
function useSetupBridge(): AudiocppSetupBridge | null {
  const platform = useRuntimePlatform();
  if (platform.kind !== "desktop") return null;
  const desktop = platform.desktopBridge;
  return desktop.windowRole === "main" ? (desktop.audiocppSetup ?? null) : null;
}

/**
 * **Make a config** (spec #962 D22): the owner picks their audio.cpp models
 * folder in the system's picker; Animama writes `animama-tts.json` there,
 * shows the start command and fills the address field (`onAddress`) without
 * saving it, and can copy its Pocket voices beside the Pocket model. Desktop
 * main window only; the folder's path never reaches this page.
 */
export function AudiocppConfigMaker({
  disabled,
  onAddress,
}: {
  disabled: boolean;
  onAddress: (address: string) => void;
}) {
  const { t } = useTranslation("voice");
  const bridge = useSetupBridge();
  const [defaultBackend, setDefaultBackend] = useState<
    AudiocppBackend | null | undefined
  >(undefined);
  const [scan, setScan] = useState<AudiocppFolderScan | null>(null);
  const [backend, setBackend] = useState<AudiocppBackend>("cpu");
  const [written, setWritten] = useState<Extract<
    AudiocppConfigResult,
    { port: number }
  > | null>(null);
  const [voices, setVoices] = useState<AudiocppPocketPackage[] | null>(null);
  const [asking, setAsking] = useState<"config" | "voices" | null>(null);
  // A voice Animama lacks stays different even after replacing, so the offer
  // is made once per folder.
  const [replacedVoices, setReplacedVoices] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!bridge) return;
    let current = true;
    bridge
      .status()
      .then((status) => {
        if (current)
          setDefaultBackend(
            status.available ? status.defaultBackend : undefined,
          );
      })
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [bridge]);

  // Hidden off the desktop, in other windows and without the embedded runtime.
  if (!bridge || defaultBackend === undefined) return null;

  const failure = (caught: unknown) => {
    const code = audiocppSetupErrorCode(caught);
    setError(
      ERROR_CODES.includes(code as (typeof ERROR_CODES)[number])
        ? t(`audiocpp.config.errors.${code as (typeof ERROR_CODES)[number]}`)
        : t("audiocpp.config.errors.generic"),
    );
  };
  const step = async (work: () => Promise<void>) => {
    setPending(true);
    setError(null);
    try {
      await work();
    } catch (caught) {
      failure(caught);
    } finally {
      setPending(false);
    }
  };

  const choose = () =>
    step(async () => {
      const result = await bridge.chooseFolder();
      if (result.cancelled) return;
      setScan(result);
      setWritten(null);
      setVoices(null);
      setReplacedVoices(false);
    });
  const write = (replace: boolean) =>
    step(async () => {
      const result = await bridge.writeConfig({
        backend: defaultBackend ?? backend,
        replace,
      });
      if (result.status === "exists") {
        // The folder gained a config since it was scanned: ask first.
        setAsking("config");
        return;
      }
      setAsking(null);
      setWritten(result);
      onAddress(`http://127.0.0.1:${result.port}`);
    });
  const copyVoices = (replace: boolean) =>
    step(async () => {
      const result = await bridge.installVoices({ replace });
      setAsking(null);
      if (replace) setReplacedVoices(true);
      setVoices(result.pocketPackages);
    });
  const copyCommand = async (command: string) => {
    try {
      await navigator.clipboard.writeText(command);
      toast.success(t("audiocpp.config.copied"));
    } catch {
      toast.error(t("audiocpp.config.copyFailed"));
    }
  };

  const busy = disabled || pending;
  const packages = voices ?? scan?.pocketPackages ?? [];
  const states = voicesByState(packages);
  const names = (state: AudiocppVoiceState) =>
    (states[state] ?? []).map(pocketVoiceLabel).join(", ");
  const packageError = packages.find((item) => item.error)?.error;

  return (
    <section
      className="border-border/60 space-y-3 rounded-lg border p-3"
      aria-label={t("audiocpp.config.title")}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-muted-foreground min-w-0 flex-1 text-xs">
          {t("audiocpp.config.help")}
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => void choose()}
        >
          {t("audiocpp.config.choose")}
        </Button>
      </div>

      {scan ? (
        <div className="space-y-2 text-xs">
          <p className="font-medium">
            {t("audiocpp.config.modelsIn", { folder: scan.folderName })}
          </p>
          {scan.models.length > 0 ? (
            <ul className="text-muted-foreground list-disc space-y-0.5 pl-4">
              {scan.models.map((model) => (
                <li key={model.file}>
                  <span className="text-foreground">
                    {model.variant && model.variant !== model.name
                      ? t("audiocpp.config.modelVariant", {
                          name: model.name,
                          variant: model.variant,
                        })
                      : model.name}
                  </span>{" "}
                  <span className="break-all">{model.file}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p role="status">{t("audiocpp.config.noModels")}</p>
          )}
          {SKIP_REASONS.map((reason) => {
            const files = scan.skipped
              .filter((item) => item.reason === reason)
              .map((item) => item.file);
            return files.length > 0 ? (
              <p key={reason} className="text-muted-foreground break-all">
                {t(`audiocpp.config.skipped.${reason}`, {
                  files: files.join(", "),
                })}
              </p>
            ) : null;
          })}
          {scan.truncated ? (
            <p className="text-warning">{t("audiocpp.config.truncated")}</p>
          ) : null}
          {scan.config === "refused" ? (
            <p className="text-destructive">
              {t("audiocpp.config.errors.config_refused")}
            </p>
          ) : null}
          {/* Once written, choosing the folder again starts over. */}
          {scan.models.length > 0 && scan.config !== "refused" && !written ? (
            <div className="flex flex-wrap items-center justify-end gap-2">
              {defaultBackend === null ? (
                <div className="mr-auto flex items-center gap-2">
                  <Select
                    value={backend}
                    onValueChange={(value) =>
                      setBackend(value as AudiocppBackend)
                    }
                    disabled={busy}
                  >
                    <SelectTrigger
                      size="sm"
                      className="w-32"
                      aria-label={t("audiocpp.config.backend")}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {CHOOSABLE_BACKENDS.map((option) => (
                        <SelectItem key={option} value={option}>
                          {t(`audiocpp.config.backends.${option}`)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <span className="text-muted-foreground">
                    {t("audiocpp.config.backendHelp")}
                  </span>
                </div>
              ) : null}
              {scan.config === "present" ? (
                <span className="text-muted-foreground">
                  {t("audiocpp.config.exists")}
                </span>
              ) : null}
              <Button
                type="button"
                size="sm"
                disabled={busy}
                onClick={() =>
                  scan.config === "present"
                    ? setAsking("config")
                    : void write(false)
                }
              >
                {scan.config === "present"
                  ? t("audiocpp.config.replace")
                  : t("audiocpp.config.write")}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {written ? (
        <div className="space-y-2 text-xs" role="status">
          <p>{t("audiocpp.config.written", { port: written.port })}</p>
          {[
            written.commands.shell,
            ...(written.commands.powershell
              ? [written.commands.powershell]
              : []),
          ].map((command, index) => (
            <div key={command} className="space-y-1">
              {index === 1 ? <p>{t("audiocpp.config.powershell")}</p> : null}
              <div className="bg-muted flex items-start gap-2 rounded-md p-2">
                <code className="min-w-0 flex-1 overflow-x-auto font-mono whitespace-nowrap">
                  {command}
                </code>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="size-6 shrink-0"
                  aria-label={t("audiocpp.config.copy")}
                  onClick={() => void copyCommand(command)}
                >
                  <Copy className="size-3.5" />
                </Button>
              </div>
            </div>
          ))}
          <p className="text-muted-foreground">
            {t("audiocpp.config.commandHelp")}
          </p>
        </div>
      ) : null}

      {scan && packages.length > 0 ? (
        <div className="space-y-1 text-xs">
          <p>{t("audiocpp.config.voices.offer")}</p>
          {states.installed?.length ? (
            <p role="status">
              {t("audiocpp.config.voices.installed", {
                count: states.installed.length,
              })}
            </p>
          ) : null}
          {states.replaced?.length ? (
            <p role="status">
              {t("audiocpp.config.voices.replaced", {
                voices: names("replaced"),
              })}
            </p>
          ) : null}
          {states.missing?.length ? (
            <p>
              {t("audiocpp.config.voices.missing", {
                count: states.missing.length,
              })}
            </p>
          ) : null}
          {states.present?.length ? (
            <p className="text-muted-foreground">
              {t("audiocpp.config.voices.present", {
                count: states.present.length,
              })}
            </p>
          ) : null}
          {states.unavailable?.length ? (
            <p className="text-muted-foreground">
              {t("audiocpp.config.voices.unavailable", {
                count: states.unavailable.length,
              })}
            </p>
          ) : null}
          {states.different?.length ? (
            <p className="text-warning">
              {t("audiocpp.config.voices.different", {
                voices: names("different"),
              })}
            </p>
          ) : null}
          {states.refused?.length ? (
            <p className="text-warning">
              {t("audiocpp.config.voices.refused", {
                voices: names("refused"),
              })}
            </p>
          ) : null}
          {states.failed?.length ? (
            <p className="text-destructive" role="alert">
              {t("audiocpp.config.voices.failed", { voices: names("failed") })}
            </p>
          ) : null}
          {packageError ? (
            <p className="text-destructive" role="alert">
              {ERROR_CODES.includes(
                packageError as (typeof ERROR_CODES)[number],
              )
                ? t(
                    `audiocpp.config.errors.${packageError as (typeof ERROR_CODES)[number]}`,
                  )
                : // Animama could not read its own voices (runtime or catalog).
                  t("audiocpp.config.voices.sourcesFailed")}
            </p>
          ) : null}
          <div className="flex flex-wrap justify-end gap-2">
            {states.different?.length && !replacedVoices ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => setAsking("voices")}
              >
                {t("audiocpp.config.voices.replace")}
              </Button>
            ) : null}
            {states.missing?.length ? (
              <Button
                type="button"
                size="sm"
                disabled={busy}
                onClick={() => void copyVoices(false)}
              >
                {t("audiocpp.config.voices.copy")}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {error ? (
        <p className="text-destructive text-xs" role="alert">
          {error}
        </p>
      ) : null}

      <ConfirmDeleteDialog
        open={asking === "config"}
        onOpenChange={(open) => !open && !pending && setAsking(null)}
        title={t("audiocpp.config.replaceTitle")}
        description={t("audiocpp.config.replaceDescription")}
        confirmLabel={t("audiocpp.config.replaceConfirm")}
        pending={pending}
        onConfirm={() => void write(true)}
      />
      <ConfirmDeleteDialog
        open={asking === "voices"}
        onOpenChange={(open) => !open && !pending && setAsking(null)}
        title={t("audiocpp.config.voices.replaceTitle")}
        description={t("audiocpp.config.voices.replaceDescription", {
          voices: names("different"),
        })}
        confirmLabel={t("audiocpp.config.replaceConfirm")}
        pending={pending}
        onConfirm={() => void copyVoices(true)}
      />
    </section>
  );
}
