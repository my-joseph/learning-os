"use client";

import React from "react";
import dynamic from "next/dynamic";
import { MathFigureSpec } from "@/types/figure";
import { VisualSpec } from "@/types/drill";
import { GeometryRenderer } from "./GeometryRenderer";
import { CartesianRenderer } from "./CartesianRenderer";
import { LAB, isDroppedNote, noteText } from "./figureStyle";

const VisualRenderer = dynamic(
  () => import("../VisualRenderer").then((mod) => mod.VisualRenderer),
  { ssr: true }
);

interface MathFigureProps {
  figure: MathFigureSpec | VisualSpec;
  className?: string;
}

export const MathFigure: React.FC<MathFigureProps> = ({
  figure,
  className = "",
}) => {
  if (!figure) return null;

  if ("kind" in figure) {
    return (
      <div
        className={`w-full p-4 flex flex-col items-center ${className}`}
        style={{
          background: LAB.plate,
          border: `1px solid ${LAB.lo}`,
          borderRadius: LAB.cardRadius,
          color: LAB.hi,
        }}
        data-figure-card="lab"
      >
        {figure.title && (
          <div className="w-full flex items-center justify-start mb-2 px-1">
            <span className="text-xs font-normal" style={{ color: LAB.edge }}>
              {figure.title}
            </span>
          </div>
        )}

        {figure.kind === "geometry_2d" && <GeometryRenderer spec={figure} />}
        {figure.kind === "cartesian_graph" && <CartesianRenderer spec={figure} />}
        {/* "Not to scale" is dropped from every figure (Lab style); other notes stay as one plain line. */}
        {!isDroppedNote(figure.note) && (
          <div className="w-full text-right px-1 mt-1 text-xs" style={{ color: LAB.edge }}>
            {noteText(figure.note)}
          </div>
        )}
      </div>
    );
  }

  return <VisualRenderer visual={figure} className={className} />;
};
