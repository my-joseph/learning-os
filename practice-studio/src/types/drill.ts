import { MathFigureSpec } from "./figure";

export type VisualElementType =
  | "polygon"
  | "circle"
  | "line"
  | "dimension-label"
  | "angle-arc"
  | "cylinder"
  | "box-3d"
  | "cone"
  | "point"
  | "axis"
  | "grid"
  | "text";

export interface VisualElement {
  type: VisualElementType;
  points?: [number, number][];
  center?: [number, number];
  coord?: [number, number];
  radius?: number;
  radiusX?: number;
  radiusY?: number;
  height?: number;
  width?: number;
  depth?: number;
  stroke?: string;
  fill?: string;
  strokeWidth?: number;
  strokeDasharray?: string;
  rightAngleAt?: [number, number];
  start?: [number, number];
  end?: [number, number];
  label?: string;
  position?: "top" | "bottom" | "left" | "right" | "center" | "hypotenuse";
  offset?: number;
  highlight?: boolean;
  startAngle?: number;
  endAngle?: number;
  x?: number;
  y?: number;
  fontSize?: number;
  color?: string;
}

/**
 * Universal Interactive Capability Spec
 * Supports Geometry, Vectors, Function Slopes, and Kinematics
 */
export interface InteractiveSpec {
  mode: "pythagoras-drag" | "cylinder-slider" | "trapezoid-drag" | "circle-radius-drag" | "vector-scrub" | "slope-probe";
  initialParams: Record<string, number>;
  constraints?: {
    min?: number;
    max?: number;
    step?: number;
  };
  labels?: {
    x?: string;
    y?: string;
    result?: string;
  };
}

export interface VisualSpec {
  type: "geometry-2d" | "geometry-3d-wireframe" | "coordinate-plane" | "physics-diagram";
  viewBox: { width: number; height: number };
  elements: VisualElement[];
  interactive?: InteractiveSpec; // Interactive Playground Specification
}

export interface Step {
  latex?: string;
  explain: string;
  unit?: string;
  unitCode?: string;
  eq?: string;
  val?: string | number;
  /** Optional ghost operation applied to both sides of the previous line, e.g. "-8", "÷4", "×(3-4i)". Display only. */
  op?: string;
  /** Optional ordered ghost working lines (same shape as `latex`, 1-6 lines) shown after the `op` ghost and before the result. Display only. */
  work?: string[];
  /** Optional "Current equations" box (1-4 equations) shown under a group's last step; only on that step. Display only. */
  state?: string[];
  /** Optional short heading shown above a contiguous run of steps. Independent of `unit`. */
  group?: string;
}

export interface ChoiceOption {
  id: string;
  label: string;
  trapTag?: string;
  tag?: string;
}

/** Client-facing redacted choice option (`provenance` stripped by `redact.ts`). */
export type RedactedChoiceOption = ChoiceOption;

/** Full on-disk choice option including distractor `provenance`. */
export interface RawChoiceOption extends ChoiceOption {
  provenance?: string;
}

export interface AnswerSpec {
  type:
    | "number"
    | "complex"
    | "expression"
    | "solution_set"
    | "interval"
    | "tuple"
    | "vector"
    | "choice"
    | "text"
    | "predict_output"
    /** @deprecated Legacy template type; use `predict_output`. */
    | "code_output"
    /** @deprecated Legacy template type; use `choice` for find-the-flaw drills. */
    | "line_number"
    /** @deprecated Legacy template type; use `choice` for find-the-flaw drills. */
    | "find_bug";
  value?: string;
  forms?: string[];
  variable?: string;
  variables?: string[];
  values?: string[];
  components?: (number | string)[];
  dimension?: number;
  vectorNotation?: boolean;
  labels?: string[];
  acceptComplex?: boolean;
  tolerance?: number;
  tol?: number;
  unit?: string;
  allowPartial?: boolean;
  allowFuncs?: string[];
  options?: ChoiceOption[];
  correct?: string;
  accepted?: string[];
  tokens?: string[];
  correctLine?: number;
  flawExplanation?: string;
  commonTrapTag?: string;
  trapValue?: string;
  flawTag?: string;
}

/** Full on-disk `answerSpec` schema including raw choice option `provenance`. */
export interface RawAnswerSpec extends Omit<AnswerSpec, "options"> {
  options?: RawChoiceOption[];
}

/** Client-facing redacted `answerSpec` with all secret answer fields stripped by `redact.ts`. */
export type RedactedAnswerSpec = Omit<
  AnswerSpec,
  | "value"
  | "values"
  | "components"
  | "correct"
  | "accepted"
  | "tokens"
  | "correctLine"
  | "flawExplanation"
  | "trapValue"
  | "flawTag"
  | "options"
> & {
  options?: RedactedChoiceOption[];
};

export interface ReferenceBadge {
  code: string;
  title: string;
  notionUrl: string | null;
}

export interface CheckComponent {
  label: string;
  ok: boolean;
}

export interface CheckDiagnostic {
  code: string;
  message: string;
}

export interface CheckResult {
  eventId?: string;
  ts?: string;
  verdict: "correct" | "equivalent_not_in_form" | "partial" | "incorrect" | "parse_error" | "invalid input" | "skipped";
  message: string;
  components: CheckComponent[];
  diagnostics: CheckDiagnostic[];
  trapMatched?: boolean;
}

export interface TestCase {
  id: string;
  name: string;
  testCode: string;
  isHidden?: boolean;
}

export interface CodeExample {
  input: string;
  output: string;
  explanation?: string;
  call?: string;
}

export interface TestResult {
  name: string;
  passed: boolean;
  durationMs?: number;
  error?: string;
  expected?: string;
  actual?: string;
}

export interface TestRunReport {
  allPassed: boolean;
  score: number;
  passedCount: number;
  totalCount: number;
  visibleResults: TestResult[];
  hiddenPassed: number;
  hiddenTotal: number;
  executionTimeMs: number;
  rawOutput?: string;
  ts?: string;
}

export interface TestRunRecord {
  ts: string;
  allPassed: boolean;
  passedCount?: number;
  totalCount?: number;
}

export interface AttemptRecord {
  eventId?: string;
  hintsUsed?: boolean;
  input: string;
  ts: string;
  verdict: string;
  diagnosticCodes?: string[];
  matchedTrap?: string;
  /** Distinguishes variant-practice attempts from original problem attempts. */
  kind?: "variant";
  /** Learner opened the equation set-up before submitting this attempt (assisted, not independent). */
  setupRevealed?: boolean;
  /** Learner opened the step-by-step solution before submitting this attempt (assisted, not independent). */
  solutionRevealed?: boolean;
  /** Learner viewed a worked example before submitting this attempt (assisted, not independent). */
  exampleViewed?: boolean;
}

export interface VariantSessionRecord {
  /** Server-only bank ID; stripped before sending to the browser so method/archetype names never leak. */
  variantId?: string;
  role: "try" | "example";
  attempts: AttemptRecord[];
  hintsRevealed?: number;
  setupRevealed?: boolean;
  stepsRevealed?: boolean;
  /** Server-side variant reset generation, incremented on reset/cycle change. */
  generation?: number;
  /** Server-side processed operation IDs for idempotent retries (stripped before sending to browser). */
  recordedOpIds?: string[];
  /** Server-only receipts for committed token Resets (operation ID → committed generation); survives Reset. */
  resetReceipts?: Array<{ key: string; generation: number }>;
  durationMs?: number;
  servedAt: string;
  /** Optional learner annotations on this similar session (isolated from the main problem). */
  divergedStep?: number | null;
  selfScore?: 1 | 0.5 | 0 | null;
  mistakes?: string[];
  mistakeNote?: string;
  revisitNote?: string;
}

export interface ReviewDispute {
  reason: string;
  issueId: string;
}

export interface ReviewFinding {
  check: string;
  severity: "must" | "should";
  line: number;
  note: string;
  hint?: string;
  disputed?: ReviewDispute;
}

export interface ReviewLintItem {
  rule: string;
  line: number;
  message: string;
}

export interface ReviewTypecheckItem {
  line: number;
  message: string;
}

export interface ReviewTestsSummary {
  passed: number;
  total: number;
  failed: string[];
}

export interface ReviewRecord {
  at: string;
  ts?: string;
  attempt: number;
  codeHash: string;
  code: string;
  tests: ReviewTestsSummary;
  lint: ReviewLintItem[];
  typecheck: ReviewTypecheckItem[];
  findings: ReviewFinding[];
  verdict: "pass" | "revise";
  explain: string | null;
  explainQuestion?: string | null;
}

export interface ProblemState {
  userInput: string;
  score: number | null;
  divergedStep: number | null;
  mistakes: string[];
  /** Tags in mistakes added by the checker, keyed by tag ID with the check timestamp. */
  autoMistakes?: Record<string, string>;
  mistakeNote?: string;
  revisitNote?: string;
  skipped?: boolean;
  lastCheck?: CheckResult | null;
  lastTestReport?: TestRunReport | null;
  testRuns?: TestRunRecord[];
  userCode?: string;
  attempts?: AttemptRecord[];
  reviews?: ReviewRecord[];
  hintsRevealed?: number;
  /** Set when the learner opens the equation set-up before any answer has been checked. */
  setupRevealedBeforeAnswer?: boolean;
  /** Set when the learner opens the step-by-step solution before the first correct answer. */
  solutionRevealedBeforeAnswer?: boolean;
  durationMs?: number;
  /** Server-only idempotency receipts for manual current-cycle duration replacements. */
  durationEditReceipts?: Array<{
    operationId: string;
    cycleStartedAt: string | null;
    previousMs: number;
    nextMs: number;
    editedAt: string;
  }>;
  /** Server-side variant sessions keyed by opaque per-problem token (e.g. "vk3m9x2"). */
  variants?: Record<string, VariantSessionRecord>;
  /** Opaque tokens for opened Similar sessions in tab order. */
  similarSlots?: string[];
  /** ISO timestamp when a worked example was first viewed for this problem. */
  exampleViewedAt?: string | null;
  /** ISO timestamp marking the start of the current review cycle (set on reset or review retry). */
  cycleStartedAt?: string | null;
  /** Server-side level when this Daily Review cycle started. */
  reviewBaseLevel?: number;
  /** ISO timestamp when a checkpoint hint was revealed during a Daily Review or retry cycle (does not modify original drill flags). */
  reviewHintRevealedAt?: string | null;
  /** ISO timestamp when equation set-up was revealed during a Daily Review cycle (does not modify original drill flags). */
  reviewSetupRevealedAt?: string | null;
  /** ISO timestamp when solution steps were revealed during a Daily Review cycle (does not modify original drill flags). */
  reviewStepsRevealedAt?: string | null;
  /** ISO timestamp when a learner self-score was applied during an active cycle (`cycleStartedAt`). */
  selfScoreAt?: string | null;
  /** Server-derived backward-compat list of bank variant IDs served (stripped before sending to browser). */
  variantsSeen?: string[];
  /** Server-derived backward-compat list of bank variant IDs substantively attempted (stripped before sending to browser). */
  variantsAttempted?: string[];
  /** Server-side processed operation IDs for idempotent retries (stripped before sending to browser). */
  recordedOpIds?: string[];
  /** Server-only receipts for committed Reset requests. */
  resetReceipts?: Array<{ key: string; cycle: string }>;
}

export type EngineeringArchetype =
  | "problem-solving"
  | "debugging"
  | "code-tracing"
  | "refactoring"
  | "project-based";

export type EngineeringCompetency =
  | "data-handling"
  | "state-management"
  | "component-design"
  | "api-integration"
  | "typescript"
  | "architecture"
  | "performance";

export interface Problem {
  id: string;
  /** Public opt-in for optional English wording practice. */
  readingPractice?: "v1";
  variantId?: string;
  sourceArchetype?: string;
  archetypeKey?: string;
  unitCode?: string;
  unitCodes?: string[];
  templateKey: string;
  level: number;
  levelLabel: string;
  category: string;
  context?: string;
  prompt: string;
  display?: string;
  plainText?: string;
  hasSetup?: boolean;
  hasHint?: boolean;
  hasVariants?: boolean;
  hasWorkedExamples?: boolean;
  codeSnippet?: string;
  language?: string;
  codeType?:
    | "problem-solving"
    | "debugging"
    | "code-tracing"
    | "refactoring"
    | "project-based"
    | "kata"
    | "implement"
    | "refactor"
    | "find-bug"
    | "predict-output"
    | string;
  archetype?: EngineeringArchetype;
  competencies?: EngineeringCompetency[];
  starterCode?: string;
  solutionCode?: string;
  entryPoint?: string;
  visibleTests?: TestCase[];
  visibleTestFiles?: string[];
  testCommand?: string;
  checkCommand?: string;
  mainFile?: string | null;
  hiddenTests?: TestCase[];
  hiddenTestCount?: number;
  workspaceFile?: string;
  workspaceDir?: string;
  vscodeUrl?: string;
  vscodeFolderUrl?: string;
  figure?: MathFigureSpec;
  visual?: VisualSpec;
  answerSpec: AnswerSpec;
  answerDisplay?: string;
  answerPlain?: string;
  inputHint?: string;
  placeholder?: string;
  checkpointHint: string;
  commonTrapTag?: string;
  trapValue?: string;
  flawTag?: string;
  form?: string;
  skill?: string;
  verificationLevel?: "machine-verified" | "partial" | "human-reviewed";
  fingerprint?: string;
  qualityGates?: Record<string, unknown>;
  steps?: Step[];
  examples?: CodeExample[];
  constraints?: string[];
  references?: string[];
  referenceBadges?: ReferenceBadge[];
  state: ProblemState;
}

/**
 * Client-facing redacted problem (always-stripped secret fields removed by `redactProblem`).
 * Conditional fields (`display`, `plainText`, `steps`, `answerDisplay`, `answerPlain`, `solutionCode`)
 * are present only once unlocked by learner `state`.
 */
export type RedactedProblem = Omit<
  Problem,
  "hiddenTests" | "trapValue" | "flawTag" | "qualityGates" | "answerSpec"
> & {
  answerSpec: RedactedAnswerSpec;
};

/**
 * Full on-disk problem schema stored in `drills/data/<UNIT>/DRL-*.json`.
 * Includes server-only and ingest verification fields stripped before sending to the browser.
 * On-disk drills are content-only (`state` lives in `progress/<DRILL_ID>.json`), AI drafts may
 * omit `templateKey` / `checkpointHint`, and test-graded PRG problems may omit `answerSpec`.
 */
export interface RawProblem
  extends Omit<Problem, "templateKey" | "checkpointHint" | "answerSpec" | "state"> {
  templateKey?: string;
  checkpointHint?: string;
  answerSpec?: RawAnswerSpec;
  state?: ProblemState;
  givens?: Record<string, unknown>;
  constants?: Record<string, unknown>;
  variables?: Record<string, unknown> | string[];
  trapDerivation?: unknown;
  trapGivens?: Record<string, unknown>;
  trapKind?: string;
  trapMutant?: string | Record<string, unknown>;
  mutants?: Array<Record<string, unknown>>;
  verify?: Record<string, unknown>;
  blindSolve?: Record<string, unknown>;
  review?: Record<string, unknown>;
  contextCheck?: Record<string, unknown>;
  figureNone?: string;
  figureWaiver?: string;
  starterLintExpected?: unknown;
  files?: Record<string, string> | Array<Record<string, unknown>>;
  qualityChecks?: Array<Record<string, unknown>>;
  unit?: string;
}

export interface MistakeTag {
  id: string;
  label: string;
  name: string;
  autoFrom: string[];
}

export interface DrillConfig {
  questionCount: number;
  difficulty: string;
  difficultyMode: string;
}

export interface SessionSummary {
  practiceStatus: "Ready" | "In Progress" | "Graded" | "Needs Retry";
  score: number;
  maxScore: number;
  accuracyPct: number;
  skippedCount?: number;
  skippedProblems?: string[];
  mistakeCategories: string[];
  divergedStepsSummary: string;
  attemptDate: string | null;
  statusOverride?: "Graded" | "Needs Retry" | null;
  syncedToNotionAt?: string | null;
  notionPageId?: string | null;
  syncedFingerprint?: string | null;
}

export interface LintOverride {
  rule: string;
  reason: string;
}

export interface DrillDocument {
  schemaVersion: string;
  drillId: string;
  subject: "MATH" | "PRG";
  unitCode: string;
  unitTitle: string;
  chapterCode: string;
  topicCode: string;
  unitNotionUrl: string | null;
  createdAt: string;
  config: DrillConfig;
  lintOverrides?: LintOverride[];
  mistakeTags: MistakeTag[];
  problems: Problem[];
  sessionSummary: SessionSummary;
  notionSyncProblems?: string[];
  localFilePath: string;
  labReadme?: string;
}

/** Client-facing redacted drill document returned by Studio API routes. */
export type RedactedDrillDocument = Omit<DrillDocument, "problems"> & {
  problems: RedactedProblem[];
};

/**
 * Full on-disk drill document schema stored in `drills/data/<UNIT>/DRL-*.json`.
 * Includes ingest/metadata fields and omits learner-owned `sessionSummary` / `state`.
 */
export interface RawDrillDocument
  extends Omit<
    DrillDocument,
    "unitNotionUrl" | "mistakeTags" | "problems" | "sessionSummary" | "notionSyncProblems" | "localFilePath"
  > {
  unitNotionUrl?: string | null;
  mistakeTags?: MistakeTag[];
  problems: RawProblem[];
  sessionSummary?: SessionSummary;
  localFilePath?: string;
  environment?: string;
  title?: string;
  topicTitle?: string;
  focusTags?: string[];
  sourceAttribution?: unknown;
  blindSolve?: Record<string, unknown>;
  review?: Record<string, unknown>;
}

export interface DrillListItem {
  drillId: string;
  subject?: "MATH" | "PRG";
  unitCode: string;
  unitTitle: string;
  chapterCode?: string;
  chapterTitle?: string;
  topicCode?: string;
  topicTitle?: string;
  createdAt: string;
  questionCount: number;
  difficultyMode: string;
  practiceStatus?: "Ready" | "In Progress" | "Graded" | "Needs Retry";
  score?: number;
  maxScore?: number;
  answeredCount?: number;
  hasNotes?: boolean;
  localFilePath: string;
}

export interface RedactedVariant {
  readingPractice?: Problem["readingPractice"];
  /** Opaque per-problem handle (e.g. "vk3m9x2"), never the bank variantId or archetype name. */
  token: string;
  id: string;
  level: number;
  levelLabel?: string;
  category?: string;
  context?: string;
  prompt: string;
  figure?: MathFigureSpec;
  visual?: VisualSpec;
  answerSpec: AnswerSpec;
  inputHint?: string;
  placeholder?: string;
  hasSetup?: boolean;
  hasHint?: boolean;
}

export interface WorkedExampleVariant {
  /** Opaque per-problem handle (e.g. "v2"), never the bank variantId or archetype name. */
  token: string;
  id: string;
  level: number;
  levelLabel?: string;
  category?: string;
  context?: string;
  prompt: string;
  figure?: MathFigureSpec;
  visual?: VisualSpec;
  answerDisplay: string;
  answerPlain: string;
  steps: Step[];
}
