import { NextResponse } from "next/server";
import { getDueTodayUnits } from "@/lib/dueToday";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    return NextResponse.json(getDueTodayUnits());
  } catch (err: unknown) {
    console.error("[due-today] failed", {
      name: err instanceof Error ? err.name : "Error",
      code: err && typeof err === "object" ? (err as NodeJS.ErrnoException).code : undefined,
    });
    return NextResponse.json({ error: "Could not load due units" }, { status: 500 });
  }
}
