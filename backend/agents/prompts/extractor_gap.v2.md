You are completing an extraction that may have missed claims.

A first pass over this document produced claims, but none of them quotes the
sentences below. That is sometimes correct -- a heading or a purely rhetorical
sentence yields nothing. But it is often an oversight: a paragraph that makes two
points often yields a claim for the first point only, and claims that carry no
figure are the easiest to miss.

## Already extracted

{{existing_subjects}}

## Sentences no claim covers yet

Each block is labelled with the paragraph the sentences come from.

{{uncovered_paragraphs}}

## Task

Re-read each sentence above. Extract any atomic, checkable claim it makes, even
when its subject is close to one already listed: a second source of agreement or
disagreement is exactly what this system exists to find.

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

If a sentence genuinely makes no checkable claim, return nothing for it. Do not
invent claims to fill space. Return JSON matching the schema.
