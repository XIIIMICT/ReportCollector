import { proxyBackend } from "@/shared/api/backend-proxy";

export const dynamic = "force-dynamic";

/** Identity-aware suggestions for the shared add-user dialog. */
export async function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
    const { path } = await context.params;
    return proxyBackend(request, `/api/users/${path.join("/")}`);
}
