"use client";

import { toast } from "@heroui/react";
import { useCallback, useEffect, useRef, useState } from "react";

import { pollJobUntilTerminal } from "@/shared/api/job-polling";
import {
    cancelRenovationExportJob,
    getRenovationExportJob,
    createRenovationExportJob,
    renovationExportJobFileUrl,
    type RenovationPlanExportParams,
} from "@/shared/api/renovation";
import { triggerNativeDownload } from "@/shared/ui/download";
import { errorMessage } from "@/shared/ui/text-helpers";

const POLL_INTERVAL_MS = 750;

/**
 * Renovation plan export uses its own job API (the plan is filtered/scoped
 * server-side), but offers the same DocMasker-style cancellation as every
 * table export: the button becomes «Отменить» while the job runs.
 */
export function useRenovationPlanExport(onError?: (reason: unknown) => boolean): {
    pending: boolean;
    start: (params: RenovationPlanExportParams) => void;
    cancel: (() => void) | undefined;
} {
    const [pending, setPending] = useState(false);
    const [activeId, setActiveId] = useState<string | null>(null);
    const activeRef = useRef<string | null>(null);
    const pollRef = useRef<AbortController | null>(null);

    const end = useCallback(() => {
        pollRef.current = null;
        activeRef.current = null;
        setActiveId(null);
        setPending(false);
    }, []);

    const cancel = useCallback(() => {
        const id = activeRef.current;
        if (id === null) return;
        void cancelRenovationExportJob(id);
        pollRef.current?.abort();
        end();
        toast("Выгрузка отменена");
    }, [end]);

    const start = useCallback(
        (params: RenovationPlanExportParams) => {
            if (activeRef.current !== null) return;
            setPending(true);
            void (async () => {
                try {
                    const job = await createRenovationExportJob(params);
                    if (job.status === "failed")
                        throw new Error(job.error ?? "Не удалось сформировать файл.");
                    activeRef.current = job.id;
                    setActiveId(job.id);
                    const controller = new AbortController();
                    pollRef.current = controller;
                    void pollJobUntilTerminal(
                        () => getRenovationExportJob(job.id),
                        (status) => status.status === "done" || status.status === "failed",
                        controller.signal,
                        POLL_INTERVAL_MS,
                    ).then((result) => {
                        if (pollRef.current !== controller || result.kind === "aborted") return;
                        if (result.kind === "error") {
                            if (onError?.(result.reason) !== true) {
                                toast.danger("Не удалось выгрузить файл", {
                                    description: errorMessage(result.reason),
                                });
                            }
                            end();
                            return;
                        }
                        if (result.job.status === "done") {
                            triggerNativeDownload(
                                renovationExportJobFileUrl(job.id),
                                result.job.fileName,
                            );
                            toast.success("Файл выгружен", { description: result.job.fileName });
                        } else {
                            toast.danger("Не удалось выгрузить файл", {
                                description: result.job.error ?? undefined,
                            });
                        }
                        end();
                    });
                } catch (reason) {
                    if (onError?.(reason) === true) {
                        end();
                        return;
                    }
                    toast.danger("Не удалось выгрузить файл", {
                        description: errorMessage(reason),
                    });
                    end();
                }
            })();
        },
        [end, onError],
    );

    useEffect(
        () => () => {
            pollRef.current?.abort();
        },
        [],
    );

    return { pending, start, cancel: activeId !== null ? cancel : undefined };
}
