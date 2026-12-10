"use client";

import React, { useId, useMemo } from "react";
import { CartesianGraphSpec, CartesianPlot } from "@/types/figure";
import { FormattedText } from "../FormattedText";
import { toMathText } from "@/lib/mathText";
import {
  placePointLabel,
  type PointLabelPlacement,
  type RectBox,
  type SvgSegment,
} from "@/lib/figureLayout";
import type { FigureTheme } from "@/types/figure";
import {
  LAB,
  LAB_THEMES,
  LINE_PROPS,
  chevronPath,
  labelMath,
  dashOf,
  labTheme,
  resolveColor,
  tickText,
  tint,
} from "./figureStyle";

const THEME_STYLES: Record<FigureTheme, { line: string; ink: string; fill: number }> = {
  indigo: { ...LAB_THEMES.indigo },
  emerald: { ...LAB_THEMES.emerald },
  amber: { ...LAB_THEMES.amber },
  rose: { ...LAB_THEMES.rose },
};

// Tick numbers: Geist Mono 500, 11px, .04em, edge colour (the only mono text in a figure).
const TICK_STYLE: React.CSSProperties = {
  fontFamily: "var(--font-mono), ui-monospace, Menlo, monospace",
  fontWeight: LAB.tickWeight,
  fontSize: LAB.tickFontSize,
  letterSpacing: LAB.tickLetterSpacing,
  fill: LAB.edge,
};
// Axis letters x, y: KaTeX italic in hi, like Studio equations.
const AXIS_LETTER_STYLE: React.CSSProperties = {
  fontFamily: "KaTeX_Math, 'Times New Roman', serif",
  fontStyle: "italic",
  fontSize: LAB.mathSize,
  fill: LAB.hi,
};

interface CartesianRendererProps {
  spec: CartesianGraphSpec;
}

type Pt = [number, number];

function tickBoxWidth(text: string): number {
  return text.length * 7.2 + 4;
}

/** True when a sampled curve passes through (or within 2px of) the box. */
function curveHitsBox(curves: readonly Pt[][], box: RectBox): boolean {
  for (const pts of curves) {
    for (let i = 1; i < pts.length; i++) {
      const [x1, y1] = pts[i - 1];
      const [x2, y2] = pts[i];
      const n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / 3));
      for (let k = 0; k <= n; k++) {
        const x = x1 + ((x2 - x1) * k) / n;
        const y = y1 + ((y2 - y1) * k) / n;
        if (x >= box.left - 2 && x <= box.right + 2 && y >= box.top - 2 && y <= box.bottom + 2) return true;
      }
    }
  }
  return false;
}

export const CartesianRenderer: React.FC<CartesianRendererProps> = ({ spec }) => {
  const clipId = `graph-clip-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const theme = spec.theme || "indigo";
  const colors = THEME_STYLES[theme] || THEME_STYLES.indigo;

  const showY = spec.yAxis !== false;
  const [xLabel, yLabel] = spec.axisLabels || ["x", "y"];
  const svgWidth = LAB.width;
  const svgHeight = showY ? LAB.height : 130;
  const padding = 48;

  const [xMin, xMax] = spec.xRange || [-5, 5];
  const [yMin, yMax] = spec.yRange || [-5, 5];

  const widthWorld = Math.max(xMax - xMin, 1e-4);
  const heightWorld = Math.max(yMax - yMin, 1e-4);

  // Auto-adaptive step calculation to prevent label collision / squishing
  const effectiveXStep = useMemo(() => {
    if (spec.xStep && widthWorld / spec.xStep <= 9) {
      return spec.xStep;
    }
    return calculateSmartStep(xMin, xMax, 6);
  }, [spec.xStep, xMin, xMax, widthWorld]);

  const effectiveYStep = useMemo(() => {
    if (spec.yStep && heightWorld / spec.yStep <= 8) {
      return spec.yStep;
    }
    return calculateSmartStep(yMin, yMax, 6);
  }, [spec.yStep, yMin, yMax, heightWorld]);

  const drawWidth = svgWidth - padding * 2;
  const drawHeight = svgHeight - padding * 2;

  // World to SVG Coordinate Conversion
  const toSvgX = React.useCallback(
    (xw: number) => padding + ((xw - xMin) / widthWorld) * drawWidth,
    [padding, xMin, widthWorld, drawWidth]
  );
  const toSvgY = React.useCallback(
    (yw: number) => svgHeight - padding - ((yw - yMin) / heightWorld) * drawHeight,
    [svgHeight, padding, yMin, heightWorld, drawHeight]
  );

  // Origin (0, 0) in SVG
  const originX = toSvgX(0);
  const originY = toSvgY(0);
  // Where the axes are drawn: at the origin, or pinned to the plot edge when 0 is out of range.
  const axisX = Math.max(padding, Math.min(svgWidth - padding, originX));
  const axisY = Math.max(padding, Math.min(svgHeight - padding, originY));

  // Sampled curves in SVG space: tick numbers go on the side away from them.
  const curves = useMemo(() => {
    const out: Pt[][] = [];
    (spec.plots || []).forEach((p) => {
      if (p.type === "function") {
        const domain = p.domain || [xMin, xMax];
        const a = Math.max(domain[0], xMin);
        const b = Math.min(domain[1], xMax);
        const pts: Pt[] = [];
        for (let i = 0; i <= 60; i++) {
          const x = a + ((b - a) * i) / 60;
          const y = p.coefficients?.length
            ? p.coefficients.reduce((acc, c) => acc * x + c, 0)
            : p.fn
              ? evaluateSafeMath(p.fn, x)
              : NaN;
          if (Number.isFinite(y)) pts.push([toSvgX(x), toSvgY(y)]);
        }
        out.push(pts);
      } else if (p.type === "curve") {
        out.push(p.points.map(([x, y]) => [toSvgX(x), toSvgY(y)] as Pt));
      } else if (p.type === "segment") {
        out.push([
          [toSvgX(p.from[0]), toSvgY(p.from[1])],
          [toSvgX(p.to[0]), toSvgY(p.to[1])],
        ]);
      }
    });
    return out;
  }, [spec.plots, xMin, xMax, toSvgX, toSvgY]);

  // Generate Grid lines
  const gridLines = useMemo(() => {
    const lines: { x1: number; y1: number; x2: number; y2: number }[] = [];
    if ((!spec.grid && spec.grid !== undefined) || !showY) return lines;

    const startX = Math.ceil(xMin / effectiveXStep) * effectiveXStep;
    for (let x = startX; x <= xMax; x += effectiveXStep) {
      const dashedX = (spec.plots || []).some((p) => p.type === "segment" && p.strokeDasharray && p.from[0] === p.to[0] && Math.abs(x - p.from[0]) < effectiveXStep * 0.04);
      if ((showY && Math.abs(toSvgX(x) - axisX) < 18) || dashedX) continue;
      if (Math.abs(x) < 1e-6) continue; // Skip axis line here
      const sx = toSvgX(x);
      lines.push({ x1: sx, y1: padding, x2: sx, y2: svgHeight - padding });
    }

    const startY = Math.ceil(yMin / effectiveYStep) * effectiveYStep;
    for (let y = startY; y <= yMax; y += effectiveYStep) {
      const dashedY = (spec.plots || []).some((p) => p.type === "segment" && p.strokeDasharray && p.from[1] === p.to[1] && Math.abs(y - p.from[1]) < effectiveYStep * 0.04);
      if (dashedY) continue;
      if (Math.abs(y) < 1e-6) continue; // Skip axis line here
      const sy = toSvgY(y);
      lines.push({ x1: padding, y1: sy, x2: svgWidth - padding, y2: sy });
    }

    return lines;
  }, [xMin, xMax, yMin, yMax, effectiveXStep, effectiveYStep, spec.grid, spec.plots, showY, axisX, toSvgX, toSvgY, padding, svgWidth, svgHeight]);

  // Dashed reference segments and point label placements (used to avoid tick/label collisions)
  const { pointPlacements, pointLabelBoxes } = useMemo(() => {
    const dashed: SvgSegment[] = [];
    const placements = new Map<number, PointLabelPlacement>();
    const boxes: RectBox[] = [];

    (spec.plots || []).forEach((p, idx) => {
      if (p.type === "segment" && p.strokeDasharray) {
        dashed.push({
          x1: toSvgX(p.from[0]),
          y1: toSvgY(p.from[1]),
          x2: toSvgX(p.to[0]),
          y2: toSvgY(p.to[1]),
        });
      } else if (p.type === "point" && p.label) {
        const placement = placePointLabel({
          sx: toSvgX(p.coord[0]),
          sy: toSvgY(p.coord[1]),
          label: p.label,
          position: p.position,
          axisX,
          axisY,
          showY,
          svgWidth,
          svgHeight,
          padding,
        });
        placements.set(idx, placement);
        boxes.push({
          left: placement.x,
          top: placement.y,
          right: placement.x + placement.width,
          bottom: placement.y + placement.height,
        });
      }
    });

    return { pointPlacements: placements, pointLabelBoxes: boxes };
  }, [spec.plots, toSvgX, toSvgY, axisX, axisY, showY, svgWidth, svgHeight, padding]);

  // A real origin: both axes cross at (0, 0). Only then does the single "0" stand in for both ticks.
  const realOrigin = showY && xMin <= 0 && xMax >= 0 && yMin <= 0 && yMax >= 0;
  // Where the axes cross in world units (0, or the nearest range edge when 0 is out of range).
  const crossX = Math.max(xMin, Math.min(xMax, 0));
  const crossY = Math.max(yMin, Math.min(yMax, 0));

  // Tick marks on axes. A number is never dropped: when its first side is taken by a curve,
  // a dashed line or a point label, it moves to the other side of the axis.
  const ticks = useMemo(() => {
    const list: { text: string; x: number; y: number; isX: boolean; side: 1 | -1; cross: boolean }[] = [];
    const taken = (box: RectBox) =>
      curveHitsBox(curves, box) ||
      pointLabelBoxes.some((b) => box.left < b.right && box.right > b.left && box.top < b.bottom && box.bottom > b.top);
    const values = (min: number, max: number, step: number, cross: number, withCross: boolean): number[] => {
      const out: number[] = [];
      const start = Math.ceil(min / step) * step;
      for (let v = start; v <= max + 1e-9; v += step) out.push(Math.round(v * 1000) / 1000);
      if (withCross && !out.some((v) => Math.abs(v - cross) < 1e-6)) out.push(cross);
      return out;
    };

    for (const x of values(xMin, xMax, effectiveXStep, crossX, showY && !realOrigin)) {
      if (Math.abs(x) < 1e-6 && realOrigin) continue; // the single "0" is drawn at the origin
      const tx = toSvgX(x);
      const cross = showY && Math.abs(tx - axisX) < 1;
      const text = tickText(x);
      const hw = tickBoxWidth(text) / 2;
      const cx = cross ? tx - hw - 6 : tx;
      const below: RectBox = { left: cx - hw, top: axisY + 5, right: cx + hw, bottom: axisY + 17 };
      const above: RectBox = { left: cx - hw, top: axisY - 17, right: cx + hw, bottom: axisY - 5 };
      const side: 1 | -1 = taken(below) && !taken(above) ? -1 : 1;
      list.push({ text, x: tx, y: axisY, isX: true, side, cross });
    }
    if (!showY) return list;

    for (const y of values(yMin, yMax, effectiveYStep, crossY, !realOrigin)) {
      if (Math.abs(y) < 1e-6 && realOrigin) continue; // the single "0" is drawn at the origin
      const ty = toSvgY(y);
      const cross = Math.abs(ty - axisY) < 1;
      const text = tickText(y);
      const w = tickBoxWidth(text);
      const left: RectBox = { left: axisX - 8 - w, top: ty - 6, right: axisX - 6, bottom: ty + 6 };
      const right: RectBox = { left: axisX + 6, top: ty - 6, right: axisX + 8 + w, bottom: ty + 6 };
      const side: 1 | -1 = taken(left) && !taken(right) ? -1 : 1;
      list.push({ text, x: axisX, y: ty, isX: false, side, cross });
    }
    return list;
  }, [
    xMin,
    xMax,
    yMin,
    yMax,
    effectiveXStep,
    effectiveYStep,
    showY,
    realOrigin,
    crossX,
    crossY,
    axisX,
    axisY,
    toSvgX,
    toSvgY,
    curves,
    pointLabelBoxes,
  ]);

  // The single "0" at a real origin goes in the first free quadrant: a line through the origin
  // (y = x) takes two of them, so it moves to a side the curve does not cross.
  const originZero = useMemo(() => {
    if (!realOrigin) return null;
    const hw = tickBoxWidth("0");
    const spots = [
      { sx: -1, sy: 1 },
      { sx: -1, sy: -1 },
      { sx: 1, sy: 1 },
      { sx: 1, sy: -1 },
    ].map(({ sx, sy }) => {
      const left = sx < 0 ? originX - 6 - hw : originX + 6;
      const top = sy > 0 ? originY + 5 : originY - 17;
      const box: RectBox = { left, top, right: left + hw, bottom: top + 12 };
      const hit =
        curveHitsBox(curves, box) ||
        pointLabelBoxes.some((b) => box.left < b.right && box.right > b.left && box.top < b.bottom && box.bottom > b.top);
      return { sx, sy, hit };
    });
    return spots.find((s) => !s.hit) ?? spots[0];
  }, [realOrigin, originX, originY, curves, pointLabelBoxes]);

  const xEnd = svgWidth - padding + 14;
  const yEnd = padding - 12;

  return (
    <div className="relative w-full flex flex-col items-center select-none overflow-hidden">
      <svg
        viewBox={`0 0 ${svgWidth} ${svgHeight}`}
        className="w-full h-auto overflow-visible"
        style={{ maxHeight: "420px" }}
        data-figure-style="lab"
      >
        <defs>
          {/* Clip path for plotted functions to remain within grid bounds */}
          <clipPath id={clipId}>
            <rect x={padding} y={padding} width={drawWidth} height={drawHeight} />
          </clipPath>
        </defs>

        {/* 1. Grid hairlines */}
        <g data-figure-part="grid">
          {gridLines.map((l, idx) => (
            <line
              key={`grid-${idx}`}
              x1={l.x1}
              y1={l.y1}
              x2={l.x2}
              y2={l.y2}
              stroke={LAB.lo}
              strokeWidth={LAB.grid}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </g>

        {/* 2. Axes: edge colour, open chevrons at the positive ends */}
        <g data-figure-part="axes" stroke={LAB.edge} {...LINE_PROPS}>
          <path d={`M${padding - 10},${axisY} L${xEnd},${axisY}`} />
          <path d={chevronPath(xEnd, axisY, 0)} />
          {showY && <path d={`M${axisX},${svgHeight - padding + 10} L${axisX},${yEnd}`} />}
          {showY && <path d={chevronPath(axisX, yEnd, -Math.PI / 2)} />}
        </g>

        {/* Axis letters */}
        <text x={xEnd + 6} y={axisY + 5} style={AXIS_LETTER_STYLE}>
          {xLabel}
        </text>
        {showY && (
          <text x={axisX + 9} y={yEnd + 2} style={AXIS_LETTER_STYLE}>
            {yLabel}
          </text>
        )}

        {/* 3. Ticks (±3px) and Geist Mono numbers */}
        <g data-figure-part="ticks">
          {ticks.map((t, idx) => (
            <g key={`tick-${idx}`}>
              <path
                d={
                  t.isX
                    ? `M${t.x},${t.y - LAB.tickHalf} L${t.x},${t.y + LAB.tickHalf}`
                    : `M${t.x - LAB.tickHalf},${t.y} L${t.x + LAB.tickHalf},${t.y}`
                }
                stroke={LAB.edge}
                {...LINE_PROPS}
              />
              {t.isX ? (
                <text
                  x={t.cross ? t.x - 8 : t.x}
                  y={t.side === 1 ? t.y + 16 : t.y - 8}
                  textAnchor={t.cross ? "end" : "middle"}
                  style={TICK_STYLE}
                >
                  {t.text}
                </text>
              ) : (
                <text
                  x={t.cross || t.side === 1 ? t.x - 8 : t.x + 8}
                  y={t.cross ? t.y - 6 : t.y + 4}
                  textAnchor={t.cross || t.side === 1 ? "end" : "start"}
                  style={TICK_STYLE}
                >
                  {t.text}
                </text>
              )}
            </g>
          ))}

          {/* Origin 0 label */}
          {originZero && (
            <text
              x={originZero.sx < 0 ? originX - 8 : originX + 8}
              y={originZero.sy > 0 ? originY + 16 : originY - 8}
              textAnchor={originZero.sx < 0 ? "end" : "start"}
              style={TICK_STYLE}
              data-figure-part="origin"
            >
              0
            </text>
          )}
        </g>

        {/* 4. Plotted Elements inside Clip Path */}
        <g clipPath={`url(#${clipId})`}>
          {(spec.plots || []).map((plot, idx) => (
            <PlotRenderer
              key={`plot-${idx}`}
              plot={plot}
              theme={spec.theme}
              xMin={xMin}
              xMax={xMax}
              toSvgX={toSvgX}
              toSvgY={toSvgY}
              defaultColor={colors.line}
            />
          ))}
        </g>

        {/* 5. Points and KaTeX Labels (Rendered on top outside clip path so labels don't get clipped) */}
        {(spec.plots || []).map((plot, idx) => {
          if (plot.type === "point") {
            const sx = toSvgX(plot.coord[0]);
            const sy = toSvgY(plot.coord[1]);
            const ptColor = resolveColor(plot.color, spec.theme);
            const placement = pointPlacements.get(idx);
            const leader = plot.label && placement ? leaderTo(sx, sy, placement) : null;

            return (
              <g key={`pt-plot-${idx}`}>
                {leader && (
                  <path
                    d={leader}
                    stroke={LAB.mid}
                    strokeWidth={LAB.stroke}
                    strokeLinecap="round"
                    strokeDasharray={LAB.dash}
                    vectorEffect="non-scaling-stroke"
                    fill="none"
                  />
                )}
                {plot.label && placement && (
                  <foreignObject
                    x={placement.x}
                    y={placement.y}
                    width={placement.width}
                    height={placement.height}
                    className="overflow-visible pointer-events-none"
                  >
                    <div
                      className="w-full h-full flex items-center justify-center whitespace-nowrap"
                      style={{
                        background: LAB.plate,
                        border: `1px solid ${LAB.lo}`,
                        borderRadius: LAB.chipRadius,
                        color: LAB.hi,
                        fontSize: LAB.labelFontSize,
                      }}
                      data-figure-part="chip"
                    >
                      <FormattedText text={labelMath(toMathText(plot.label))} />
                    </div>
                  </foreignObject>
                )}
                <circle
                  cx={sx}
                  cy={sy}
                  r={LAB.pointRadius}
                  fill={plot.hollow ? LAB.plate : ptColor}
                  stroke={plot.hollow ? ptColor : LAB.plate}
                  strokeWidth={LAB.ring}
                  vectorEffect="non-scaling-stroke"
                />
              </g>
            );
          }
          if (plot.type === "text") {
            return (
              <foreignObject
                key={`txt-plot-${idx}`}
                x={toSvgX(plot.coord[0]) - (plot.anchor === "start" ? 0 : 60)}
                y={toSvgY(plot.coord[1]) - 13}
                width={120}
                height={26}
                className="overflow-visible pointer-events-none"
              >
                <div
                  className={`w-full h-full flex items-center ${
                    plot.anchor === "start" ? "justify-start" : "justify-center"
                  }`}
                >
                  <span
                    className="whitespace-nowrap"
                    style={{ fontSize: LAB.labelFontSize, color: plot.color ? resolveColor(plot.color, spec.theme) : colors.ink }}
                  >
                    <FormattedText text={labelMath(toMathText(plot.text))} />
                  </span>
                </div>
              </foreignObject>
            );
          }
          return null;
        })}
      </svg>
    </div>
  );
};

/** Dashed leader from a point to the nearest edge of its label chip (none when they almost touch). */
function leaderTo(sx: number, sy: number, box: PointLabelPlacement): string | null {
  const nx = Math.max(box.x, Math.min(box.x + box.width, sx));
  const ny = Math.max(box.y, Math.min(box.y + box.height, sy));
  const d = Math.hypot(nx - sx, ny - sy);
  if (d < 9) return null;
  // Start at the ring edge so the dash does not sit under the dot.
  const k = (LAB.pointRadius + 3) / d;
  return `M${sx + (nx - sx) * k},${sy + (ny - sy) * k} L${nx},${ny}`;
}

const PlotRenderer: React.FC<{
  plot: CartesianPlot;
  theme: CartesianGraphSpec["theme"];
  xMin: number;
  xMax: number;
  toSvgX: (xw: number) => number;
  toSvgY: (yw: number) => number;
  defaultColor: string;
}> = ({ plot, theme, xMin, xMax, toSvgX, toSvgY, defaultColor }) => {
  const line = (color?: string, dashed = false) => ({
    stroke: resolveColor(color, theme, dashed) || defaultColor,
    ...LINE_PROPS,
  });

  if (plot.type === "function") {
    const domain = plot.domain || [xMin, xMax];
    const dStart = Math.max(domain[0], xMin);
    const dEnd = Math.min(domain[1], xMax);

    const steps = 80;
    const dx = (dEnd - dStart) / steps;
    const points: [number, number][] = [];

    for (let i = 0; i <= steps; i++) {
      const x = dStart + i * dx;
      let y = 0;

      if (plot.coefficients && plot.coefficients.length > 0) {
        // Polynomial: [a_n, ..., a_1, a_0]
        y = plot.coefficients.reduce((acc, coeff) => acc * x + coeff, 0);
      } else if (plot.fn) {
        y = evaluateSafeMath(plot.fn, x);
      }

      if (!isNaN(y) && isFinite(y)) {
        points.push([toSvgX(x), toSvgY(y)]);
      }
    }

    if (points.length < 2) return null;

    const pathD = points.reduce(
      (acc, [x, y], idx) => (idx === 0 ? `M ${x} ${y}` : `${acc} L ${x} ${y}`),
      ""
    );

    return <path d={pathD} {...line(plot.color, !!plot.strokeDasharray)} strokeDasharray={dashOf(plot.strokeDasharray)} />;
  }

  if (plot.type === "curve") {
    if (plot.points.length < 2) return null;
    const d = plot.points
      .map(([x, y], i) => `${i === 0 ? "M" : "L"} ${toSvgX(x)} ${toSvgY(y)}`)
      .join(" ");
    return <path d={d} {...line(plot.color, !!plot.strokeDasharray)} strokeDasharray={dashOf(plot.strokeDasharray)} />;
  }

  if (plot.type === "segment") {
    const [x1, y1] = plot.from;
    const [x2, y2] = plot.to;
    const ax = toSvgX(x1);
    const ay = toSvgY(y1);
    const bx = toSvgX(x2);
    const by = toSvgY(y2);

    return (
      <g>
        <line x1={ax} y1={ay} x2={bx} y2={by} {...line(plot.color, !!plot.strokeDasharray)} strokeDasharray={dashOf(plot.strokeDasharray)} />
        {plot.arrow && <path d={chevronPath(bx, by, Math.atan2(by - ay, bx - ax))} {...line(plot.color)} />}
      </g>
    );
  }

  if (plot.type === "slope_triangle") {
    const [x1, y1] = plot.p1;
    const [x2, y2] = plot.p2;

    const sx1 = toSvgX(x1);
    const sy1 = toSvgY(y1);
    const sx2 = toSvgX(x2);
    const sy2 = toSvgY(y2);
    const cornerX = sx2;
    const cornerY = sy1;
    const amber = labTheme("amber");
    const legs = { stroke: amber.line, ...LINE_PROPS, strokeDasharray: LAB.dash };

    return (
      <g>
        {/* Tint fill, no stroke */}
        <polygon
          points={`${sx1},${sy1} ${cornerX},${cornerY} ${sx2},${sy2}`}
          fill={tint(amber.line, amber.fill)}
          stroke="none"
        />
        {/* Horizontal run leg */}
        <line x1={sx1} y1={sy1} x2={cornerX} y2={cornerY} {...legs} />
        {/* Vertical rise leg */}
        <line x1={cornerX} y1={cornerY} x2={sx2} y2={sy2} {...legs} />
        {/* Hypotenuse line */}
        <line x1={sx1} y1={sy1} x2={sx2} y2={sy2} stroke={defaultColor} {...LINE_PROPS} />
      </g>
    );
  }

  return null;
};

// Safe, clean expression evaluator for mathematical functions
function evaluateSafeMath(fn: string, x: number): number {
  try {
    const linearMatch = fn.match(/^(-?\d*\.?\d*)\*?x\s*([+-]\s*\d+\.?\d*)?$/i);
    if (linearMatch) {
      const mStr = linearMatch[1];
      const m = mStr === "" || mStr === "+" ? 1 : mStr === "-" ? -1 : parseFloat(mStr);
      const cStr = linearMatch[2] ? linearMatch[2].replace(/\s+/g, "") : "0";
      const c = parseFloat(cStr) || 0;
      return m * x + c;
    }

    const clean = fn.replace(/\s+/g, "").replace(/\^2/g, "*x");
    const val = clean.replace(/(\d)x/gi, "$1*" + x).replace(/x/gi, `(${x})`);
    return evaluateArithmetic(val);
  } catch {
    return 0;
  }
}

// Pure arithmetic parser (No eval, no Function constructor)
function evaluateArithmetic(expr: string): number {
  let pos = 0;

  function peek(): string {
    return expr[pos] || "";
  }

  function get(): string {
    return expr[pos++] || "";
  }

  function parseNumber(): number {
    let str = "";
    if (peek() === "-") {
      str += get();
    }
    while (/[0-9.]/.test(peek())) {
      str += get();
    }
    return parseFloat(str) || 0;
  }

  function parseFactor(): number {
    if (peek() === "(") {
      get(); // '('
      const val = parseExpr();
      if (peek() === ")") get(); // ')'
      return val;
    }
    return parseNumber();
  }

  function parseTerm(): number {
    let val = parseFactor();
    while (peek() === "*" || peek() === "/") {
      const op = get();
      const next = parseFactor();
      if (op === "*") val *= next;
      else if (op === "/" && next !== 0) val /= next;
    }
    return val;
  }

  function parseExpr(): number {
    let val = parseTerm();
    while (peek() === "+" || peek() === "-") {
      const op = get();
      const next = parseTerm();
      if (op === "+") val += next;
      else if (op === "-") val -= next;
    }
    return val;
  }

  return parseExpr();
}

// Adaptive nice step algorithm (1, 2, 5, 10 rule)
function calculateSmartStep(min: number, max: number, targetTicks: number = 6): number {
  const span = Math.max(max - min, 1e-4);
  const rawStep = span / targetTicks;
  const power = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const normalized = rawStep / power;

  let mult = 1;
  if (normalized < 1.6) {
    mult = 1;
  } else if (normalized < 3.5) {
    mult = 2;
  } else if (normalized < 7.5) {
    mult = 5;
  } else {
    mult = 10;
  }
  const step = mult * power;
  if (span >= 6 && step < 1) {
    return 1;
  }
  return Math.round(step * 1000) / 1000;
}
