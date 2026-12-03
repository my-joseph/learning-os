import { notFound } from "next/navigation";
import { getEnglishUnit } from "@/lib/english/units";
import { EnglishUnitClient } from "@/components/english/EnglishUnitClient";

export default function EnglishUnitPage({ params }: { params: { unit: string } }) {
  const unit = getEnglishUnit(params.unit);
  if (!unit) notFound();
  return <EnglishUnitClient unitCode={unit.code} />;
}
