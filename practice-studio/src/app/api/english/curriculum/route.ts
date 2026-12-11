import { buildEnglishCatalog } from "@/lib/english/curriculum";
import { ENGLISH_UNITS } from "@/lib/english/units";
import { loadIdMapTitles } from "@/lib/paths";

export const dynamic = "force-dynamic";

/** The English Topic / Chapter / Unit titles for the sidebar tree: codes and titles only, never answers or ids. */
export function GET() {
  return Response.json(buildEnglishCatalog(loadIdMapTitles(), Object.keys(ENGLISH_UNITS)), { headers: { "Cache-Control": "no-store" } });
}
