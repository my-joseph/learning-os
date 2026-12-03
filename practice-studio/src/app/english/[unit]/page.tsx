import { notFound } from "next/navigation";
import { ENG_T01_C01_U04 } from "@/lib/english/units/ENG-T01-C01-U04";
import { EnglishUnitClient } from "@/components/english/EnglishUnitClient";

export default function EnglishUnitPage({ params }: { params: { unit: string } }) {
  if (params.unit !== ENG_T01_C01_U04.code) notFound();
  return <EnglishUnitClient unitCode={ENG_T01_C01_U04.code} />;
}
