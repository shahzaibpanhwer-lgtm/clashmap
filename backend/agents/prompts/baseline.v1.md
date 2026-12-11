You are an expert research analyst. Below are {{count}} source documents on the
same topic. Read all of them carefully and compare what they say.

## Sources

{{sources}}

## Documents

{{documents}}

## What to produce

A complete list of findings. Each finding is one of:

- **CONTRADICTION** -- the sources say things that differ on the same subject in a
  way an analyst would need to notice.
- **CONSENSUS** -- two or more sources say compatible things about the same subject.
  They need not use the same words or the same precision.
- **UNIQUE** -- a point only one source makes, that an analyst would want to know.

Be exhaustive: go through every document section by section. Check every number,
forecast, date and directional call against what the other sources say about the
same thing.

## Contradiction types

Give every CONTRADICTION exactly one type:

- **DIRECT** -- the claims point in opposite directions or are mutually exclusive.
  "Prices will rise" vs "prices will fall". "Two cuts" vs "no cuts".
- **NUMERIC** -- the claims give different figures for the same quantity, over the
  same period, under the same conditions. "$3,450/oz average" vs "$2,900/oz average".
- **TEMPORAL** -- the figures or views differ, but the claims are about different time
  frames, or one source is newer and is updating an older view. Check the publication
  dates above. A later document revising an earlier projection is usually an update,
  not a disagreement.
- **CONDITIONAL** -- the claims hold under different stated conditions or scenarios,
  so both can be true at once. "If X, prices rise" vs "if not-X, prices fall".

TEMPORAL and CONDITIONAL are not true contradictions; they are differences with an
explanation. Classify them as such when the explanation is present in the text.
Do not reach for them to explain away a real disagreement. Watch for the same
quantity written in different units (for example tonnes and kilotonnes, TWh and
GWh): equal values are agreement, not a contradiction.

## Evidence

Every finding cites evidence: for each source involved, the document id, one
sentence saying what that source states, and an **exact quote** copied word for
word from that document. Copy the quote character for character; do not
paraphrase, shorten or fix it. A CONTRADICTION or CONSENSUS cites at least two
different documents; a UNIQUE finding cites exactly one.

For each finding also give a short subject and a one- or two-sentence explanation
an analyst could read on its own.

Return JSON matching the schema.
