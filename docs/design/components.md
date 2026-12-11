# Practice Studio component catalog

Use this catalog with the [design tokens](system.md) and the [reference gallery](references/README.md) whenever a Studio surface needs a control or pattern.

## Extend before create

Learner decision, 2026-11-25.

1. Identify the role of the requested UI. Look for the shared button, icon button, row, section header, chip or segmented switcher, menu, dialog or overlay, badge, or input that already serves this role.
2. Use its existing variant if it fits. For a new need within that role, add a named variant to the shared component. Use design tokens exclusively for its visual values. Keep the behavior, keyboard affordances, and responsive states in the shared implementation.
3. For a change to an existing component's size, weight, or colour, determine how broadly the learner wants it applied. For a global change, update the shared token or base and verify its callers. For a single surface, add a variant and opt in there. If the intended reach is unclear, ask the learner before changing the shared default.
4. Create a shared component only for a genuinely new role. Explain the role and why existing components cannot serve it in the PR. Add the export and its props or variants to this catalog in the same change. Get learner approval before introducing a colour.
5. Source a new role from shadcn/ui first (https://ui.shadcn.com, the Studio's base library — learner decision 2026-11-22/25): if the shadcn registry has a component for the role, add it into `practice-studio/src/components/ui/shadcn/` (shadcn CLI or its published source), keep its Radix behaviour and accessibility, restyle it only with Studio tokens, express differences as variants, and add it to this catalog. Write a custom component only when shadcn/ui has nothing for the role; say so in the PR body with the shadcn components you checked.

## External libraries

Learner decision, 2026-11-25.

- Allowed categories are shadcn-ecosystem registries that distribute Tailwind and Radix copy-paste components, headless libraries, and domain libraries for charts, code editors, math input (MathLive), or 3D rendering (three.js).
- Themed UI kits such as MUI, Mantine, Chakra, and Ant Design are excluded.
- Get learner approval for every new library and reuse one library per role. Wrap external UI in a Studio component, restyle it with Studio tokens, and add it to this catalog. Check the bundle size impact and lazy-load heavy libraries.

### Approved libraries

The dates record policy approval for these Studio choices.

| Library | Role | Reason | Approved date |
| :--- | :--- | :--- | :--- |
| Radix / shadcn/ui | Headless primitives and component registry | Accessible controls with local source styled by Studio tokens. Includes the Code Block registry item and shared Button. | 2026-11-25 |
| [shadcn Typeset](https://ui.shadcn.com/docs/typeset) | Prose rhythm | Local copy of the MIT-licensed CSS, adapted to Studio tokens and Tailwind 3. | 2026-11-26 |
| `cmdk` | Command palette | Keyboard navigation and command selection for Studio Search. | 2026-11-25 |
| `motion` | Motion | Shared animation and reduced-motion support. | 2026-11-25 |
| `lucide-react` | Icons | Shared semantic icons, including Code Block copy feedback. | 2026-11-25 |
| `shiki` | Syntax highlighting | Code Block uses Studio's existing lazy language loader and GitHub themes. | 2026-11-25 |
| `katex` | Math display | Renders mathematical notation in learning content. | 2026-11-25 |
| `mathlive` | Math input | Provides structured math editing and the virtual keyboard. | 2026-11-25 |
| `recharts` | Charts | Powers the shadcn Chart registry item. A lazy chunk keeps the chart library out of the initial drill bundle. | 2026-11-26 |
| `three`, `@react-three/fiber`, `@react-three/drei` | 3D figures | Renders interactive geometry in lazy-loaded views. | 2026-11-25 |
| `class-variance-authority` | Component variants | Defines shared variants, including Code Block surfaces and lines. | 2026-11-25 |
| `clsx`, `tailwind-merge` | Class composition | Power Studio's `cn` helper, which supplies the Code Block registry's `cn` dependency. | 2026-11-25 |
| [Isometric](https://isometric.buildlab.in) engine (vendored, MIT, Abhishek Mallick) | Interactive isometric line figures | Local copy in `src/lib/isometric/` ported to React 18; Studio-token theme in `src/components/isometric/isometric.css`. **Experimental — not used in drills, unit pages or the main UI until the learner polishes and approves it.** Demos only in `/playground` and its `/playground/[id]` details (Lever, Pulley, Disk method and Cube). | 2026-11-26 |
| [`matter-js`](https://brm.io/matter-js) (`0.20.0`, MIT) | Physics simulation | Lazy-loaded Collisions previews and details use precomputed Matter.js frames and the Isometric renderer. **Experimental. Approved for Playground only. Drill use requires learner approval.** | 2026-11-26 |

## Shared UI exports

Paths are relative to `practice-studio/src/components/ui/`. Radix parts accept the underlying primitive props unless the catalog says otherwise. DOM parts accept the native element props and support `className`. forwarded refs follow their rendered elements.

| File | Exports | Variants, props and use |
| :--- | :--- | :--- |
| `AssistErrorNotice.tsx` | `AssistErrorNotice` | Use for failed Math and Programming assist requests. Pass `message` and optionally `onRetry` and `retrying`. Uses the operational `warningTone` recipe. |
| `CodeBlock.tsx` | `CodeBlock` | Use `variant="full-file"` for a filename, line numbers, and optional highlighted or selectable lines. Use `terminal` for CLI transcripts and Run checks output, with an optional `title`, `status`, or `exitCode`. Terminal preserves `$ ` command markers and omits line numbers; pass styled `children` (with `code` as the Copy text) for coloured ✓ / ✗ rows. The PRG Run checks area is one terminal: `$ npm run check`, one ✓ / ✗ / – row each for Tests (Vitest-style `1 failed | 13 passed (14)`), Lint, Types and Review, then failure lines, then the passed/failed footer. Both headers offer Wrap lines and Copy. Use `snippet` (default) for headerless code, `inline-example` for paired Input and Output, or `wrapped` for short assertions and diagnostic output. Pass `language` to highlight supported code with Studio's Shiki themes. |
| `ConfirmDialog.tsx` | `ConfirmDialog` | `open`, `title`, `description`, `onConfirm`, `onCancel`. Optional `confirmLabel`, `cancelLabel`, `destructive` (defaults to true). Focus starts on Cancel. |
| `CopyButton.tsx` | `CopyButton` | `text`, `className`, `children`, `copiedContent`. Optional `timeoutMs`, `title`, `ariaLabel`, `requireClipboard`. Switches to copied feedback. |
| `Heading.tsx` | `Heading` | Use `variant="page"` (default) for the page h1 and `variant="section"` for a prominent h2 or empty-state title. Do not put the curriculum ID above the title; the learner copies IDs from the row menu. |
| `Numeral.tsx` | `Numeral` | Use `variant="sm"` (default) for Geist tabular figures at the surrounding text size. Use `variant="lg"` for Roboto Slab tabular figures at 14 px or larger, including scores, mastery, Due today and the question timer. |
| `ListDot.tsx` | `ListDot` | Use for structured UI lists. `kind` is `task` (default), `info`, or `limit` with optional `className`. Not used in the PRG problem view: its Visible tests, Constraints and review findings lists have no bullets (learner 2026-11-26). |
| `ListRow.tsx` | `ListRow` | Sidebar button with `leading`, a single-line `label`, and a reserved `trailing` slot. The slot appears on hover, keyboard focus, or selection. Use `variant="tree"` and `treeDepth={1 | 2 | 3 | 4}` for fixed 32 px curriculum rows. The tree row keeps its full-width surface and indents its contents. Use weight 400 at every tree level and medium (500) for the current row. Topic uses `foreground`; deeper rows use `foreground-control`. Pass `treeRow` with an independent `action` and optional `preview`. The action keeps its space and appears on hover, focus, selection, or while its menu is open. The title uses ellipsis at rest and fades over the final 28 px beside visible actions on desktop. `actionOpen` keeps the surface highlighted, `highlighted` marks a search target, and `surfaceProps` applies attributes to the wrapper. Use `CommandItem` for the cmdk adapter. Use `variant="summary"` with `asChild` and a list item for an informational row with wrapping text and an independent action. |
| `Shape.tsx` | `Shape` | Decorative Cojeev signature contour. Pass a `name` from the signature set and a semantic colour class. Used in Playground. |
| `SectionHeader.tsx` | `SectionHeader` | Compact disclosure button. Pass `expanded`, the controlled panel ID in `controls`, and `onClick`. The trailing chevron follows the expanded state. Pair with a panel managed by the caller. |
| `ThemeToggleButton.tsx` | `ThemeToggleButton` | `theme` is `light` or `dark`. Pass `onToggle` and optional `className`. Use `variant="header"` for the Studio toolbar. |
| `ToastStack.tsx` | `ToastStack` | `status` message or null and `onClearStatus`. Renders and dismisses status, warning and error feedback. |
| `shadcn/AlertDialog.tsx` | `AlertDialog`, `AlertDialogTrigger`, `AlertDialogPortal`, `AlertDialogOverlay`, `AlertDialogContent`, `AlertDialogHeader`, `AlertDialogFooter`, `AlertDialogTitle`, `AlertDialogDescription`, `AlertDialogAction`, `AlertDialogCancel` | Modal confirmation parts. Header and footer take div props. Action and Cancel each accept Button `variant` and `size`, defaulting to `destructive` and `secondary` respectively. |
| `shadcn/Badge.tsx` | `Badge`, `badgeVariants` | `variant` accepts `default`, `status`, `secondary`, `outline`, `destructive`, `success` or `ghost`. Use `choice` for a fixed 24 px option marker and `answerPart` for a result breakdown. Supports `asChild` and span props. Use status recipes for verdict colours. |
| `shadcn/Button.tsx` | `Button`, `buttonVariants`, `IconButton` | `variant` accepts `primary` (default), `secondary`, `outline`, `ghost` or `destructive`. `size` accepts `default`, `sm`, `compact`, `lg`, `icon` or `iconSm`. Supports `asChild` and native button props. Pair `variant="headerUtility"` with `size="headerIcon"` for the adjacent Theme and Playground controls. `variant="headerPrimary"` is the blue primary version at the same `headerIcon` size; never add `size-*` or `min-*` classes to a header control. The Playground link passes `data-selected` and `aria-current` on Lab routes. Use `IconButton` for a labelled icon-only action. Its `hitArea` is `expanded` (uses surrounding padding) or `padded` (an inset highlight inside the touch box). Use `sidebarToggle` for the 44 px mobile and 32 px desktop navigation toggle, or `sidebarAction` for a tree row’s 44 px mobile and 28 px desktop action trigger. See the math answer variants below for answer fields, palette keys and feedback actions. |
| `shadcn/Card.tsx` | `Card`, `CardHeader`, `CardTitle`, `CardDescription`, `CardContent`, `CardFooter` | Framed surface with `variant="default"`, `variant="feedback"`, or `variant="playground"` for the shared Playground border, radius and surface. Pair feedback geometry with a status recipe. Card accepts `asChild`. Parts take div, heading or paragraph props as appropriate. |
| `shadcn/Chart.tsx` | `ChartContainer`, `ChartTooltip`, `ChartTooltipContent` | Local shadcn Chart registry adaptation for Tailwind 3. Pass a sized container, a Recharts chart as its child and a `ChartConfig` with labels and token colours. The container exposes each colour as `--color-<key>`. Use `ChartTooltipContent` for the themed item label and value. |
| `shadcn/CodeBlock.tsx` | `CodeBlock`, `CodeBlockHeader`, `CodeBlockTitle`, `CodeBlockActions`, `CodeBlockContent`, `CodeBlockLine`, `CodeBlockFooter` | Local adaptation of the shadcn Code Block registry parts. Feature code uses the Studio `CodeBlock` wrapper for highlighting, wrap preference, copy feedback, and named variants. |
| `shadcn/Collapsible.tsx` | `Collapsible`, `CollapsibleTrigger`, `CollapsibleContent` | In-place disclosure. Use the root's controlled `open` and `onOpenChange`, or `defaultOpen`. |
| `shadcn/Command.tsx` | `Command`, `CommandLoading`, `CommandInput`, `CommandList`, `CommandGroup`, `CommandItem` | cmdk parts for command menus. Pass cmdk props such as `shouldFilter`, input `value` and `onValueChange`, group `heading`, and item `onSelect`. CommandItem adds the ListRow slots and defaults to size `md` and tone `secondary`. A trailing action sits next to the option in the DOM to keep it independently focusable. Pass `selected` to show that action while the option or its menu is active. |
| `shadcn/Dialog.tsx` | `Dialog`, `DialogTrigger`, `DialogClose`, `DialogPortal`, `DialogOverlay`, `DialogContent`, `DialogTitle`, `DialogDescription` | DialogContent takes `position` (`center` or `top`), `closeButtonSize`, `closeButtonClassName`, `overlayPreset` and `overlayClassName`. DialogOverlay has `preset="default"` or `preset="search"`. Use `top` with the `search` scrim for command search. The search scrim has no blur. |
| `shadcn/Drawer.tsx` | `Drawer`, `DrawerTrigger`, `DrawerClose`, `DrawerPortal`, `DrawerContent`, `DrawerTitle`, `DrawerDescription` | DrawerContent takes `overlayClassName` and `side` (`right` by default, `left` for navigation). Right opens as a bottom sheet below `md`. |
| `shadcn/HoverCard.tsx` | `HoverCard`, `HoverCardTrigger`, `HoverCardContent` | Supplemental preview using the raised surface, border, and medium shadow tokens, with `p-space-3` padding. It opens with the shared popover motion; `side="right"` slides in from the left (`popoverFromLeft`). For a list of rows use `TreeHoverPreview` instead. |
| `TreeHoverPreview.tsx` | `TreeHoverPreviewHost`, `useTreePreviewTrigger` | One shared hover card for a list (sidebar tree). The first card opens after 500 ms; while it shows, moving to another row moves the same card to that row (`quick`, 160 ms) and swaps its content without a fade, so cards never stack. Desktop pointer only; hides on scroll, window blur and when the row menu opens. Render the host once per list. |
| `shadcn/Input.tsx` | `Input`, `inputVariants` | Native input props with `type="text"` by default. `variant` is `default` (framed), `embedded` (inside a shared field), or `answer` (inside the shared answer field). |
| `shadcn/Popover.tsx` | `Popover`, `PopoverTrigger`, `PopoverAnchor`, `PopoverClose`, `PopoverContent`, `RowMenu`, `RowMenuTrigger`, `RowMenuContent`, `RowMenuItem` | PopoverContent defaults to `align="center"` and `sideOffset={6}`. Use RowMenu for secondary actions anchored to a row. RowMenuContent accepts `placement="sidebar"` (right) or `"search"` (below, above the dialog layer). RowMenuItem uses `density="touch"` by default. Use `"compact"` only to preserve the existing Search and sidebar menu geometry. |
| `shadcn/Skeleton.tsx` | `Skeleton` | Loading placeholder. Pass div props and size utilities through `className`. |
| `shadcn/Tabs.tsx` | `Tabs`, `TabsList`, `TabsTrigger`, `TabsContent`, `SegmentedChips`, `SegmentedNav`, `SegmentedNavItem` | TabsList sets `variant` to `default` (segmented) or `underline`. TabsTrigger inherits it and accepts an override. Root and parts take Radix selection, value and orientation props. Use `SegmentedChips` for a single-select filter group with `label`, `options`, `value` and `onValueChange`. Chips use pressed-button semantics. Use `variant="answerMode"` with two labelled options and optional icons for the sliding answer mode switch. Use `SegmentedNav` for two navigation links with a sliding indicator. It takes `variant="sidebar" | "header" | "rail"` and `activeIndex={0 | 1}`. Wrap each link or unavailable segment in `SegmentedNavItem` and pass its visual `selected` state. Keep `aria-current` on the active link. |
| `shadcn/Tooltip.tsx` | `TooltipProvider`, `Tooltip`, `TooltipTrigger`, `TooltipPortal`, `TooltipContent` | Brief contextual labels. Provider defaults to `delayDuration={300}`. Trigger accepts `asChild` and `title` for the hydration fallback. Content defaults to `sideOffset={6}` and `collisionPadding={8}`. |

## Session charts

`review-sync/DonutChart.tsx` exports `DonutChart` for the four drill outcome counts in Review & Sync. Load it client-side inside a same-size placeholder. The card supplies the central `Numeral` score, accessible image label, and visually hidden outcome table. The chart uses `statusTone` for segment colours and keeps the assisted arc outlined.

Use the shared Button's `resultSuccess` variant for a disabled **Synced** action. It uses the accessible correct-status fill and keeps the geometry of `resultPrimary`.

## Playground experiments

The Studio header opens `/playground`. The index links to seven `/playground/[id]` details. The three old `/ui-poc` routes redirect into Playground. The Programming workspace keeps its own Labs section at `/code/lab/[labId]`.

- `playground/PlaygroundCard.tsx` exports `PlaygroundCard` and `PlaygroundCardFooter`. Pass an experiment and a preview as children. The figure is live and interactive in the grid; the footer title (with an arrow) links to the detail page, which adds the full readout. The 5:4 figure area and title/caption footer keep their size while loading.
- `playground/PlaygroundShowcase.tsx` exports `PlaygroundShowcase`, `PlaygroundReadout`, `PlaygroundStats` and `PlaygroundStat`. Pass a figure, title, caption and optional readout to the shared Playground frame. Pass `reset` to show the shared Reset button. Collisions puts Reset next to Play and calls the same showcase reset. Pass `layout="wide"` to the frame and readout when a control-heavy detail needs to stack below the extra-large breakpoint. Use the readout with an optional control and a grid of stat tiles. A stat takes a label, value and optional detail.

### Showcase loops

- Lever, Pulley, Collisions, Disk method, Cube and Shapes demonstrate themselves while visible and idle on the grid and on their detail pages. UI components are a static showcase.
- Hover, keyboard focus within the card, and touch or drag stop playback and return the figure to default settings with a short glide. Playback starts again after two visible idle seconds. Grid figures always restart. On detail pages, a learner edit holds the current settings until Reset. Reset restores defaults and re-arms playback for the next release.
- The engine shares one frame clock and sleeps offscreen or in a hidden tab. Reduced motion starts figures at their defaults and disables autoplay. Live readouts follow the figure during playback. Screen reader announcements stay quiet during automated motion.
- To add a loop, host the stage inside `data-showcase="grid"` or `data-showcase="detail"` and use `showcaseLoop` in place of the engine's normal `loop`. Provide `defaults()` to restore the figure and animate its return and `play(seconds)` to feed an 8–14 second script with pauses. Return true when the script changes a target or an input. Call `change()` for actual learner edits, including adjacent controls. Keep keyboard focus and live telemetry in the figure's existing control and readout paths.

- Collisions reuses its precomputed frames for autoplay, learner playback, and scrubbing. Its four-case script holds each impact frame for 1.5 seconds so the detail readout can show velocities, momentum and kinetic energy before and after contact.

## Rendered prose

Render prompts, explanations, worked examples and review text with `FormattedText`. It uses the Studio Typeset preset for block content. Pass `block` for standalone prose that may contain a single line. Use `density="compact"` in dense cards and secondary panels. Markdown lists use native markers, tables use header cells and row dividers, and display math accepts `$$…$$` or `\[…\]` on its own lines.

Use backticks within prose and `<code className="inline-code">` for standalone inline code such as a prompt header function name. Both use the borderless, softly filled Typeset treatment. Fenced blocks use the shared CodeBlock or Terminal, with spacing supplied by Typeset.

## Markdown code fences

Use ```` ```js {3,7-9} title="app.js" ```` for a numbered code block with a filename. Line numbers start at 1 and ranges include both ends. The attributes are optional and can appear in either order. Unrecognized metadata is ignored.

Use ```` ```terminal ```` for shell transcripts. The aliases `console` and `shell-session` use the same variant. Start command lines with `$ ` and keep output on its own lines. The title defaults to Terminal and can be set with `title="…"`.

## Control variants

- `IconButton`, `SegmentedChips`, `ListRow`, and `RowMenuItem` share `size="xs" | "sm" | "md"` for 28, 32, and 36 px, and `tone="default" | "secondary" | "primary" | "destructive"`. The defaults are `md` for IconButton, `xs` for SegmentedChips, and `sm` for ListRow and RowMenuItem.
- `selected` sets `data-selected`. SegmentedChips derives it from `value` and also sets `aria-pressed`. cmdk owns the option's selection and arrow navigation.
- `disabled` blocks activation. `loading` adds `aria-busy` and disables the same control in place. Keep the icon, label and action slots mounted so states preserve their box size.
- `ListRow` defaults to a larger touch box when needed. Use `touchTarget="expanded"` when the visual row must stay compact and the surrounding layout has space for the hit area. Reserve the space around expanded targets.

## Studio shell patterns

Use these shared controls when working on the Studio shell.

| Role | Existing implementation | Options |
| :--- | :--- | :--- |
| Curriculum row and section header | `DrillSwitcher` in `components/shell/DrillSwitcher.tsx` | ListRow tree rows and SectionHeader disclosures for Programming Labs and Drills. The Topic → Chapter → Unit → Leaf rows come from one shared `CurriculumTreeGroups` in `components/shell/CurriculumTree.tsx`, used by Math, Programming and English. A unit with no questions yet (`empty: true` on its `unit-group` entry) shows greyed with "No questions yet" for screen readers; it is not clickable, not in the Tab order and skipped by the arrow keys. It uses the existing muted tokens, no new colour. |
| English 3-pane layout (`/english/*`) | `EnglishShell` in `components/english/EnglishShell.tsx`: `StudioSidebarFrame`, `StudioHeaderFrame`, `StudioRightPanelFrame` and `CurriculumTreeGroups` | Left sidebar: the subject picker, then the shared Search trigger (`StudioSearchTrigger`, same place and look as Math, Cmd/Ctrl K), then three pinned rows (Practice, My words, Sentence Builder), then the Topic → Chapter → Unit → skill tree (Reading, Writing, Listening, Mixed rows; empty units, Listening and skills with no items greyed). Centre: the open exercise. English practice shares Math’s `ChoiceOptionGroup`, `QuestionTimer` and `ProblemNavFooter`. **Question N of M** counts across a Mixed run. The top bar shows the skill and unit title. Right: the review panel (`ReviewPanel` in `components/english/ReviewPanel.tsx`: Due today, Practise reading/writing, What I get wrong, closed while a question is open through `ReviewGate`), with the same open/close toggle as Math; below 1024 px the toggle opens it in a Drawer. Search opens the shared `StudioSearchPalette` with English entries (pinned rows, Topic, Chapter, Unit, skill rows and the Writing drill leaf; Listening and empty units show greyed and never navigate; a Topic, Chapter or Unit opens its first available page). Header: an icon-only primary (blue) "+" (filled on purpose: learner decision 2026-12-10, the only header exception to one filled primary action per screen) (`variant="headerPrimary" size="headerIcon"`, aria-label and tooltip "New word") next to the theme toggle, the same size as its neighbours (44 px on phones, `control-sm` on desktop; never override the size), opens the New word dialog; English only. Guard: `tests/headerControlSize.test.tsx` fails when the "+" size classes differ from the Theme toggle's. Mobile uses the same drawer as Math. |
| Search row and search icon | `StudioSearchTrigger` in `components/shell/StudioSearchPalette.tsx` | Full-width ListRow in the sidebar and a compact toolbar icon. |
| Search overlay and filter chip | `StudioSearchPalette` in `components/shell/StudioSearchPalette.tsx` | Dialog search preset, SegmentedChips, and CommandItem rows. |
| Row menu | `DrillRowActions` in `components/shell/DrillRowActions.tsx` | RowMenu with sidebar and search placements. |
| Subject picker | `SubjectPicker` in `components/workspace/SubjectPicker.tsx`, subjects in `lib/subjects.ts` | Popover list of subjects (bold name, grey one-line description, check on the current one). Add a subject with one `SUBJECTS` entry. |

## Figure style (Lab)

Problem figures (`practice-studio/src/components/MathFigure`) use the Lab figure style (learner decision 2026-12-10). The rule is `rules/03_stem.md` §3; the sample spec is `STYLE.md` in the shared `learningos/figure-style` folder. Tokens live in `figureStyle.ts` and equal `math_engine/figure_svg.py`. Math labels, chip text and axis letters render at 17 px; KaTeX scales its text by 1.21em, so the CSS size is 17 / 1.21 (`LAB.labelFontSize`). Chips are 24 px high with 8 px side padding. The origin "0" moves to a quadrant the curve does not cross.

- Every drawn line is 1.5 with round caps and joins and `vector-effect: non-scaling-stroke`; grid hairlines are 1 px `lo`. A `strokeWidth` in a spec is accepted and ignored; any dash becomes `1.5 3`.
- Card: white, 1 px `lo` border, radius 12. Zinc neutrals; theme line 600, text ink 700, fill the line colour at 14–16% as a solid tint.
- Arrowheads are open chevrons (two 7 px arms at ±150°), never filled triangles. Points are r 4 with a white ring (hollow: white fill, coloured stroke); vertex dots r 3.5; the right-angle marker is a 14 px corner.
- Labels use KaTeX like Studio equations. Cartesian point labels sit in a chip (white, 1 px `lo`, radius 6) joined by a dashed `mid` leader. Tick numbers are Geist Mono 500, 11 px, `.04em`, with a real minus, on the side away from the curve. A tick number is never dropped: if a curve, dashed line or label is in the way it moves to the other side of the axis, and when the axes cross away from the origin both crossing values are labelled (x and y; only a real origin gets the single "0"). A bare `?` in a label is an ordinary symbol (`{?}`), so `l = ?` keeps its space. Titles are shown as stored. Axis letters are KaTeX italic.
- No "Not to scale" note, badge or banner is drawn, even when a label is `?`. Nothing in a figure marks an answer (zero-leak is unchanged).

## Math answer variants

| Role | Shared variant | Geometry and state |
| :--- | :--- | :--- |
| Check answer | IconButton with `hitArea="answer"`, `size="sm"` and `tone="answerCheck"` | 44 px on phones and 32 px on desktop. Pass `loading` to disable the control and announce that the check is in progress. |
| Math template keys and palette toggle | IconButton with `hitArea="answer"` | Use `paletteQuick` or `paletteDisclosure` with `size="xs"` (28 px desktop), and `paletteKey` with `size="sm"` (32 px desktop). All are 44 px on phones. Pass `selected` to the disclosure and retain `aria-expanded`. |
| Math input and plain text | SegmentedChips with `variant="answerMode"` | Two equally sized segments with a sliding indicator. Height is 44 px on phones and 28 px on desktop. |
| Choice option | Button with `variant="choice"`, `size="choiceWrap"` or `size="choiceStack"`, and Badge with `variant="choice"` | Keep the radio semantics on the button. Use the status recipes for the option and its label badge. The touch height is at least 44 px. |
| Previous, Next, Review & sync | Button with `size="answerNav"`, `variant="answerNav"` or `variant="answerNavReview"` | The quiet navigation controls are 44 px tall on phones and 32 px on desktop. |
| Result card and actions | Card with `variant="feedback"`, Button with `variant="resultOutline"`, `variant="resultPrimary"` or `variant="resultLink"`, Badge with `variant="answerPart"` | Use `size="resultAction"` for the outline and primary variants and `size="resultLink"` for secondary actions. All have 44 px targets on phones. |

## Math assist variants

| Role | Shared variant | Geometry and state |
| :--- | :--- | :--- |
| Reset, Hint, equation set-up and Show steps | Button with `variant="assist"` and `size="assistInline"` | Use Collapsible for disclosures. Buttons are at least 44 px square on phones and size to their labels on desktop. |
| Skip | Button with `variant="assist"` and `size="assistSkip"` | Keeps a 44 px phone target and a 36 px desktop height. |
| Solution or worked example steps | Card with `variant="assistPanel"` for a group and `variant="assistStep"` for each row | The panel uses the secondary surface and the rows use the raised surface. |
| Flag a diverged step | Button with `variant="assistFlag"` and `size="assistFlag"` | The quiet flag appears on row hover or focus. Use the wrong-status recipe on the active row. |
| Self-score and mistake tags | Button with matching `variant` and `size` of `assistScore` or `assistTag` | Keep `aria-pressed`, the appropriate status recipe, and the existing disabled opacity. Both use 44 px phone targets and a 28 px desktop minimum. |
| SimilarTabStrip | TabsList with `variant="similar"`, Badge with `variant="tabMark"`, and IconButton with `size="sm"`, `tone="tabAdd"` and `hitArea="tabAdd"` | The scrolling row contains the main tab, opened Similar tabs in order, and a trailing **+** button outside the tablist. Use manual activation for tabs and a Tooltip for the add action, lock, loading, exhaustion, or retry message. The button uses a 44 px touch target and a 32 px desktop hit area. Tabs stay 44 px tall on phones and 36 px on desktop. Status marks and the accent invitation keep the same geometry across states. |
| Timer pause and resume | IconButton with `hitArea="timer"`, `size="timer"`, and `tone="timer"` or `"timerPaused"` | The toggle is 44 px on phones and 24 px on desktop. Keep the accessible label and pressed state. |
| Timer reset | IconButton with `hitArea="timer"`, `size="timer"`, and `tone="timerQuiet"` | Optional faint reset button next to the pause toggle (`opacity-quiet` at rest, full on hover/focus); 44 px on phones and 24 px on desktop. |
| Paused question text | `pausedFadeClass(paused)` from `practice-studio/src/lib/pausedFade.ts` on the prompt, figure and (PRG) examples and constraints | `opacity-subtle` with `transition-opacity duration-panel ease-standard`, and `motion-reduce:transition-none`. Never wrap the timer row, Pause/Resume or the answer area; on a line-choice question fade only the intro and outro, not the selectable lines. Not applied once a question is locked after a correct answer. |
| Pagination and Review | Button with `variant="stepper"`, `size="stepper"` or `"stepperCompact"`, and Badge with `variant="stepMarker"` | Use navigation semantics and the status recipes on the circles. Both densities preserve the 44 px phone target. The marker can use `asChild` for its scale animation. |
| Worked example navigation | Button with matching `variant` and `size` of `exampleBack`, `exampleQuiet`, or `examplePrimary` | Breadcrumb, text disclosure and filled action share the worked example's text scale and preserve 44 px phone heights. |
