import { useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";

import { useRuntimePlatform } from "@/platform/RuntimePlatformProvider";
import { Button } from "@/ui/components/button";
import { ConfirmDeleteDialog } from "@/ui/components/confirm-delete-dialog";
import type {
  AudiocppBackend,
  AudiocppConfigResult,
  AudiocppFolderScan,
  AudiocppPocketPackage,
  AudiocppSetupBridge,
} from "../../../../../shared/desktop-runtime";
import {
  FolderModels,
  PocketVoices,
  audiocppSetupErrorCode,
  audiocppSetupErrorText,
} from "./audiocpp-folder";
import { BackendChoice } from "./BackendChoice";

/** The desktop main window's setup bridge, or `null` anywhere else. */
function useSetupBridge(): AudiocppSetupBridge | null {
  const platform = useRuntimePlatform();
  if (platform.kind !== "desktop") return null;
  const desktop = platform.desktopBridge;
  return desktop.windowRole === "main" ? (desktop.audiocppSetup ?? null) : null;
}

/**
 * **Make a config** (spec #962 D22), for owners who start the server
 * themselves: the owner picks their audio.cpp models folder in the system's
 * picker; Animama writes `animama-tts.json` there, shows the start command and
 * fills the address field (`onAddress`) without saving it, and can copy its
 * Pocket voices beside the Pocket model. Desktop main window only; the
 * folder's path never reaches this page.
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
  const [asking, setAsking] = useState(false);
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

  const step = async (work: () => Promise<void>) => {
    setPending(true);
    setError(null);
    try {
      await work();
    } catch (caught) {
      setError(
        audiocppSetupErrorText(t, audiocppSetupErrorCode(caught)) ??
          t("audiocpp.config.errors.generic"),
      );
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
    });
  const write = (replace: boolean) =>
    step(async () => {
      const result = await bridge.writeConfig({
        backend: defaultBackend ?? backend,
        replace,
      });
      if (result.status === "exists") {
        // The folder gained a config since it was scanned: ask first.
        setAsking(true);
        return;
      }
      setAsking(false);
      setWritten(result);
      onAddress(`http://127.0.0.1:${result.port}`);
    });
  const copyVoices = (replace: boolean) =>
    step(async () => {
      const result = await bridge.installVoices({ replace });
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

      {scan ? <FolderModels scan={scan} /> : null}
      {/* Once written, choosing the folder again starts over. */}
      {scan &&
      scan.models.length > 0 &&
      scan.config !== "refused" &&
      !written ? (
        <div className="flex flex-wrap items-center justify-end gap-2 text-xs">
          {defaultBackend === null ? (
            <BackendChoice
              value={backend}
              onChange={setBackend}
              disabled={busy}
            />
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
              scan.config === "present" ? setAsking(true) : void write(false)
            }
          >
            {scan.config === "present"
              ? t("audiocpp.config.replace")
              : t("audiocpp.config.write")}
          </Button>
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

      {scan ? (
        <PocketVoices
          key={scan.folderName}
          packages={voices ?? scan.pocketPackages}
          busy={busy}
          onCopy={copyVoices}
        />
      ) : null}

      {error ? (
        <p className="text-destructive text-xs" role="alert">
          {error}
        </p>
      ) : null}

      <ConfirmDeleteDialog
        open={asking}
        onOpenChange={(open) => !open && !pending && setAsking(false)}
        title={t("audiocpp.config.replaceTitle")}
        description={t("audiocpp.config.replaceDescription")}
        confirmLabel={t("audiocpp.config.replaceConfirm")}
        pending={pending}
        onConfirm={() => void write(true)}
      />
    </section>
  );
}
