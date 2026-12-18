# ADR 17: Answers are checked with answer keys, and differences with a paired bootstrap

## Context

Until Day 29 the answers were measured by *grounded*: the answer cites a page with the answer,
with a real quote. That shows where an answer comes from, not whether it is right. An open answer
needs a judge (M4), but most questions in `mini` have a short, checkable core: a number, a name,
a list of terms.

## Decision

- Every answerable question gets `answer_keys`: the parts that a right answer cannot leave out,
  with alternatives separated by `|`. Keys are stems (`onar` matches `onarılması`) and numbers
  are compared by value (`otuz` = `30` = `thirty`, `15.000` in Turkish = `15,000` in English).
  Loading a dataset fails if the expected answer does not have its own keys.
- **Correct**: the answer has every key. **Supported**: correct and grounded, the goal of
  DocGauge.
- Every share is reported with a 95% bootstrap interval. Two settings are compared question by
  question (paired bootstrap); a winner is named only if the interval of the difference leaves
  zero (`dataset compare`).
- `mini` becomes version 2: the same questions and evidence, plus keys. Saved reports keep the
  raw answers, so `dataset score` scores the v1 runs again without asking the model.

## Results (mini, 32 answerable questions, scored again)

| Setting | Correct | Supported | Grounded |
|---|---:|---:|---:|
| Llama 3 8B, answer-v1, 5 sources | 78 (62-91) | 34 (19-50) | 47 (31-62) |
| Llama 3 8B, answer-v2, 5 sources | 66 (50-81) | 38 (22-53) | 59 (41-75) |
| Llama 3 8B, answer-v2, 8 sources | 69 (53-84) | 41 (25-56) | 59 (41-75) |
| Llama 3 8B, answer-v2, repair | 66 (50-81) | 38 (22-53) | 62 (47-78) |
| Qwen2.5 7B, answer-v2 | 69 (53-84) | 44 (28-62) | 56 (38-72) |
| Qwen2.5-VL 3B, answer-v2 | 66 (50-81) | 9 (0-19) | 9 (0-19) |

Paired differences:

- **answer-v1 → v2:** Correct −12 points (−25 to −3), worse on 4 questions, better on none:
  **decided, v1 is better.** Grounded +12 (−6 to +31) and Supported +3 (−16 to +22) are not
  decided. Where v2 lost, it copied a neighbouring sentence of the source as the answer instead
  of answering (kvkk-01, tuketici-07), gave half of a range (belediye-02), or abstained
  (belediye-06).
- 8 sources, repair and Qwen2.5 7B against Llama 3 8B with v2: no difference is decided.

## Consequences

- ADR 16 chose answer-v2 by grounded alone, and that gain is not decided. v2 stays the default
  for now, because on the goal (Supported) neither prompt wins. The next prompt must keep v2's
  quote rules and stop copying a sentence as the answer. It is measured with `dataset compare`,
  not by reading a few answers.
- 32 questions only decide large differences. The 150-question set (Day 34) narrows the
  intervals to about ±8 points.
- Keys check what must be there, not what must not: an answer with the right number and a wrong
  one beside it passes. Open answers and that case need the judge (Day 33).
