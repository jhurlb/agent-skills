# Choose a visual by the reader's question

Use this guide for a proposed or existing figure, a comparison buried in prose, or a process that is hard to follow. A clear sentence is a successful outcome.

## Make the decision

1. Finish the sentence “After seeing this, a reader can ___ so they can ___.” Choose one main verb, such as look up, rank, compare, locate, trace, predict or diagnose. Identify the likely secondary question. Consider prior knowledge, reading time, screen size, print, assistive technology, bandwidth and whether readers will return.
2. Inventory the evidence. Identify what one row represents, the unit and denominator, ordered versus unordered categories, relevant baseline, measured or modeled status, missing values, uncertainty and which details are safe to expose. Reject any design requiring information the source lacks.
3. Compare a sentence or table with the strongest graphical alternative. Test the same realistic query on both. Which lets the reader answer correctly, with less scanning, memory, decoding or arithmetic? What plausible mistake would each encourage? Prefer the simplest design that preserves the necessary precision and caveats. Explain the deciding tradeoff briefly to the writer.
4. Pick a default that answers the main question on first viewing. Add another view only for a different useful task. A comparison graphic can lead into an exact table. A timeline can accompany a procedure. When the table already shows the pattern clearly, keep it alone.

## Match the form to the evidence

| What the reader needs to do | First choice | When to change it |
|---|---|---|
| Understand one result, warning or small contrast | Sentence with unit and baseline | Add a small comparison only if words obscure scale. A headline number needs scope. |
| Find an exact value, compare unlike units, follow a rule or audit arithmetic | Table with meaningful row and column headers | Align like values and precision. Put units in headers. For a long table, lead with the result and offer detail separately. |
| Rank categories or see distance from a target | Ordered horizontal bars from zero, with a labeled target line when relevant | Preserve meaningful order, including policy progression. Use a dot plot for close values or a nonzero scale. Label borderline cases with enough precision to resolve the decision. |
| Compare a few series across categories | Grouped bars or aligned dots | Prefer small multiples with the same scales when many series compete. Use a paired dot plot or slope chart to connect the same subjects before and after. |
| Follow a quantity over time | Line for sampled levels, steps for known jumps, columns for amounts per period | Preserve time spacing and gaps. Two snapshots rarely establish a trend. Avoid implying continuous measurements between sparse observations. |
| See the direction and extremes within each interval | Candlesticks when genuine open, high, low and close values exist and the reader cares about both movement and range | Check that both endpoints lie between low and high in every interval. For high and low only, use a range plot. For quartiles and a median, use a box plot. For closing values alone, use a line. [Candlestick anatomy](https://plotly.com/python/candlestick-charts/) |
| Estimate one dominant share of a whole | A labeled fraction, simple 100% bar or pie with a few distinct slices | Use a pie only for nonnegative, mutually exclusive parts of one complete total. Include unknowns and check sums before rounding. For close shares or comparisons across groups, use bars or aligned dots. Never turn overlapping responses into slices. [ONS guidance on pies](https://service-manual.ons.gov.uk/data-visualisation/chart-types/pie-and-doughnut-charts) |
| Compare composition across groups | 100% stacked bars with sample sizes | Use ordinary stacks for additive absolute totals. For precise comparisons of middle segments, align them on a common baseline in separate views. |
| Understand how a total changed | Waterfall from a verified starting value to a reconciled ending value | Use only additive, signed contributions. Keep overlapping estimates and alternative scenarios separate. |
| See spread, skew or outliers | Raw dots for small samples, histogram for a distribution, box plots for multiple distributions | Show sample sizes and bin choices. Define whiskers. For a percentile or “how many finish within X?” use a cumulative curve or a direct fraction. Never infer a distribution from a mean. |
| Compare estimates and their uncertainty | Points with labeled intervals, or a band for a time series | State interval type, source and level. Keep observed ranges, uncertainty and scenario bounds distinct. Avoid invented confidence intervals and unsupported winner claims. |
| Investigate a relationship or tradeoff | Scatterplot with one dot per paired observation | Label constraints, outliers and any uncertainty. Separate unlike units into aligned views. Do not infer causation from association. |
| Find a pattern across two categorical dimensions | Heatmap with a labeled scale and a distinct missing-data treatment | Use a table if exact cells matter more. A diverging scale needs a meaningful midpoint. |
| Understand place, sequence or movement | Map for spatial patterns, timeline for order, flow diagram for paths | Use rates on area maps when exposure varies. Prefer ranked bars for geographic ranking. Use weighted flows only when widths reconcile. Use a decision tree for branching instructions. |

For additional guidance on choosing a form and a baseline, see [the ONS chart selection guide](https://service-manual.ons.gov.uk/data-visualisation/chart-types/choosing-a-chart-type).

## Decide whether motion earns its place

Ask what the reader would miss in two labeled stills. Use the answer to choose one of three approaches.

- **Stay static** when a reader compares amounts, ranks, looks up a value, needs both endpoints together, or might miss a brief event. Prefer side-by-side states, arrows or numbered steps. Skip opening flourishes, animated counting and looping bars.
- **Use a short animation as the main explanation** when the essential idea is the order of operations, a handoff, changing geometry, a queue, a race or a feedback loop. Give the reader persistent state labels and a static equivalent. For example, show how a first request changes what a second request can reserve.
- **Keep the chart and add a replay** when readers need the result at a glance and also want to see how it arose. Keep the summary in view. Label the replay as observed, modeled or illustrative. Use the same units, identities and scales in both views. If values were only measured at endpoints, show discrete states. Never invent intermediate measurements or suggest that playback speed is actual elapsed time.

For a replay, specify the opening state, turning point, final state and what changes in each step. Start paused with a useful still. Prefer user-initiated playback with pause, replay, step and a way to reach the end. Allow uninterrupted reading. Honor reduced motion with instant state changes and manual steps. Avoid flashing and rapid camera moves. Announce meaningful state changes without reading every frame. Supply a labeled static sequence or equivalent text for print, blocked scripts and readers who skip motion. [W3C motion guidance](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html) and [playback guidance](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html).

## Decide what the reader can do with it

Every control should answer a named follow-up question. Remove controls that change appearance alone or make the primary answer harder to find.

| Follow-up question | Useful action | Check before offering it |
|---|---|---|
| Which items made up this total? | Select a bar or labeled row to open its breakdown, then return to the overview | Require actual linked records. Reconcile children to the parent or explain exclusions. Keep context, filters, units, denominator, focus and selection on return. |
| Why did these two policies differ? | Select a policy for its rule, outcome, evidence and caveat, or compare two aligned rows | Distinguish a detail view from a breakdown. A description alone cannot establish cause. |
| Does the conclusion hold for my group? | Filter or highlight a cohort while keeping the full baseline available | Show active selections, updated counts and denominator. Offer reset. Distinguish zero results from unavailable or suppressed data. |
| What if an assumption changes? | Switch between supported scenarios or vary a defined model input | Label simulations, state what stays fixed, constrain inputs to defensible bounds and offer a baseline. Two scenarios justify two choices, not a continuous slider. |
| What happened near the spike? | Inspect a point, brush a range, zoom with overview or step through events | Preserve the full context and units. Distinguish sampling gaps and aggregated values. A tooltip alone cannot carry an essential qualification. |
| Can I check the arithmetic? | Reveal an exact table, methods or a sanitized download | Recompute derived values. Serve only shareable records. Never embed raw private data behind a filter, tooltip or hidden panel. |

Target one useful action first. Only add complexity when the evidence and audience justify it. Respect the medium. Email, Markdown and print usually need a static figure and a short conclusion. On a small screen, show the main comparison first and move detail below. If the data cannot support the requested interaction, state what is missing and choose an honest alternative.

## Check what the reader will actually see

- Write a title naming the measure and scope. Give the main finding in words, label units and time, identify the source and distinguish modeled from measured values. A caption should explain the decision or the limitation. Avoid repeating every label.
- Recompute values at source precision before rounding. Verify the sort order, denominator, thresholds, sample sizes, units and final totals. Treat missing data separately from zero. Avoid 3D decoration, unexplained area encodings, inconsistent panel scales and dual axes that imply a relationship. Label any justified log or narrowed axis.
- Use labels, shapes or patterns as well as color. Give graphics a concise text alternative and supply the important values, relationships and exceptions in nearby text, a table or a description. Use real table headers. [W3C complex image guidance](https://www.w3.org/WAI/tutorials/images/complex/) and [table guidance](https://www.w3.org/WAI/tutorials/tables/).
- Check narrow, wide and printed views. Test keyboard, focus return, touch and reduced motion. Avoid hover-only access and color-only meaning. Check default, alternate, boundary, empty and restored states as applicable. Confirm numbers, labels, annotations and accessible descriptions update together. [Keyboard guidance](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html).
- Inspect generated markup, inline data, hidden series, tooltip text, accessible labels, URLs, map coordinates, downloads and embedded metadata for private details. Aggregate or suppress identifying small groups. A hidden chart series is still distributed data.
- Read the result without interacting. Then try one realistic follow-up. If the reader must memorize one frame to compare another, keep both visible. If the display changes the apparent conclusion without changed evidence, revise it. Record which checks were actually performed.

## Example of editorial judgment

A study compares policies against a fixed capacity limit. A reader wants to find the policies below the limit and see how many tasks each allowed. Use horizontal bars for peak usage, a labeled capacity marker, and an aligned count for admissions. Give exact values for near ties. Keep the metric precise through the headline, axis, tooltip and alternative text. A build admitted with caching enabled gives no evidence of an actual cache hit or time saved. Keep a table available for checking averages. The policies are alternatives, so their peaks cannot form a pie. A high and an average do not provide the four values needed for candlesticks.

For the separate question “How did the second request lose its place?”, use a brief, optional step-through showing the first reservation, the remaining capacity and the second decision. If only summary results exist, show a clearly labeled illustrative example. If there is no event record, never present the example as a replay of the study.
