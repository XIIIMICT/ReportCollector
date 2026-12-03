import { requestJson } from "@/shared/api/api-error";

/** An existing app user offered in every project's «Добавить пользователя» dialog. */
export type UserSuggestion = {
    id: string;
    email: string;
    fullname: string;
};

/**
 * Search all app users for a project's add-user dialog.
 *
 * The backend excludes users already actively assigned to that project and
 * sorts by full name. Inactive links ARE returned so selecting one reactivates
 * the existing membership instead of creating a duplicate.
 */
export async function suggestProjectUsers(
    projectKey: string,
    query: string,
    signal?: AbortSignal,
): Promise<UserSuggestion[]> {
    const params = new URLSearchParams({ project: projectKey, q: query, limit: "20" });
    return requestJson(`/api/users/suggest?${params}`, { signal: signal ?? null });
}
