import { proxyBackend } from "@/shared/api/backend-proxy";

export const dynamic = "force-dynamic";

/**
 * The «Мэппинги» dictionaries are read-only; the main mapping table is edited
 * through this proxy (administrator-only on the backend).
 */
type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(request: Request, context: RouteContext) {
    const { path } = await context.params;
    return proxyBackend(request, `/api/mappings/${path.join("/")}`);
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const DELETE = handle;
