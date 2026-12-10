You are completing an extraction that may have missed claims.

A first pass over this document produced claims from some paragraphs but none from
the paragraphs below. That is sometimes correct -- a heading or a purely rhetorical
passage yields nothing. But it is often an oversight, especially for claims that
carry no figure.

## Already extracted

{{existing_subjects}}

## Paragraphs with no claims yet

{{uncovered_paragraphs}}

## Task

Re-read each paragraph above. Extract any atomic, checkable claim it makes that is
NOT already covered by the list of subjects above.

Remember that a claim need not contain a number. Statements about flows, trends,
direction or market conditions are claims:
  - "ETF inflows resumed in 2026" -> a claim
  - "Supply growth remains constrained" -> a claim
  - "Central banks remain net buyers" -> a claim

Field rules, unchanged from the first pass:

- `quote` must be copied **VERBATIM** from the paragraph, character for character.
- `paragraph_index` is the integer labelling the paragraph.
- `subject` is a canonical lower-case noun phrase, no figures, no direction, so that
  two documents writing about the same thing produce the same string.
- `value` is a bare number or null; `unit` is a unit alone, never a number.
- `time_ref` is the period the claim is about ("2027", "end-2026").
- `conditions` is an explicit stated precondition ("If the dollar index falls below
  95") or null. A plain time period is NEVER a condition.
- `stance` is positive, negative or neutral.

If a paragraph genuinely makes no checkable claim, return nothing for it. Do not
invent claims to fill space. Return JSON matching the schema.
