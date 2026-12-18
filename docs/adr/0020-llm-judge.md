# ADR 20: A judge model grades answers, and counts only as far as it agrees with a person

## Context

Answer keys (ADR 17) check the parts that a right answer cannot leave out. They cannot see an
answer that has the key and is still wrong ("seven members, not 9"), they do not grade partial
answers, and an open question without keys cannot be checked at all. A language model can read
the whole answer, but its grades are a measurement of their own: they must be checked before
any result rests on them (validity rule 1 of the plan).

## Decision

- **The judge compares, it does not answer.** `judge-v1` gets the question, the reference answer
  of the dataset and the answer to grade, and is told that the reference is right and not to use
  its own knowledge. It writes one line of JSON, the reason before the verdict:
  `correct`, `partial` or `incorrect`. Source markers are removed before it reads the answer.
- **No answer is not asked about:** "not found" or an error is `incorrect` without a request.
  Unanswerable questions are not graded; abstaining measures them.
- **Only `correct` counts as right** in a share. `partial` is kept, to see where the judge and
  the person draw the line.
- **A verdict the judge's output does not hold is an error, not a guess.** JSON first, then a
  single verdict word; two different words are an error. Errors are asked again on the next run.
- **Calibration against a person:** `dataset labels` draws 50 answers with a fixed seed into a
  sheet with an empty `human` field. A person grades them by the rules of the prompt, without
  seeing the judge's verdicts. `dataset calibrate` reports the agreement and **Cohen's kappa**,
  with a bootstrap interval, for the three verdicts and for right or not, a confusion matrix
  and the answers where they differ.
- **The rule:** the judge may be a main metric only if the whole 95% interval of kappa (right or
  not) is above 0.6 ("substantial", Landis and Koch), on at least 30 answers. Otherwise answer
  keys stay the main metric and the judge is reported next to them.
- `dataset judge` also reports the judge's agreement with the answer keys. That is no
  calibration, since the keys are a measurement too, but it shows quickly where the two differ.
- **A second prompt grades the answer's language too (`judge-v2`).** A reader who asks in
  Turkish expects a Turkish answer. `judge-v2` is told the question's language and grades an
  answer whose own sentences are in another language at most `partial`. Quotations from the
  documents, single foreign words and answers of only numbers or names do not count. `judge-v1`
  stays as it was published and grades the content alone, so the two can be compared on the
  same sheet: the difference is what the language rule changes. Verdicts are written to
  `<sheet>.<prompt>-<judge>.jsonl`, one file per prompt. `judge-v1` stays the default,
  because it agreed better with the person (Results).
- The judge should be of another model family than the graded model: a model tends to rate its
  own way of writing higher. The command warns when a model grades its own answers.

## Results

Not measured yet. The sheet
[experiments/labels/mini-v2-llama3.jsonl](../../experiments/labels/mini-v2-llama3.jsonl) holds 50
answers of Llama 3 8B (with the search and with the oracle pages), labelled by the rules of
`judge-v2`: 34 `correct`, 9 `partial`, 7 `incorrect`. Seven of the partial labels are right
answers in English to Turkish questions. The labels were drafted by Claude and checked by the
author.

Judge: Qwen 2.5 7B through Ollama, temperature 0, another family than the graded Llama 3.
50 answers, no judge errors.

| Prompt | Right or not: agree | kappa (95%) | Three verdicts: agree | kappa (95%) |
|---|---:|---:|---:|---:|
| judge-v1 | 76% | 0.43 (0.15 to 0.68) | 68% | 0.31 (0.08 to 0.54) |
| judge-v2 | 68% | 0.31 (0.05 to 0.56) | 64% | 0.31 (0.06 to 0.55) |
| judge-v1 + language rule in code | 86% | 0.70 (0.48 to 0.88) | 80% | 0.63 (0.43 to 0.81) |

**Neither judge is a main metric.** Answer keys stay the main metric.

- **judge-v1** is lenient about language, as it was told to be. Six of its seven "correct"
  verdicts where the person said `partial` are English answers to Turkish questions. The
  other disagreements are cases where it is stricter than the person: it wants the date and
  law number that the question did not ask for, or it marks down extra detail.
- **judge-v2 did not learn the rule and became stricter elsewhere.** It still calls the same
  English answers right, with reasons such as "matches the reference in facts and language".
  It also marked down more right Turkish answers (24 of 34 instead of 29), for "a different
  word order", "omits the currency" or "more information than asked". A longer rule made a 7B
  judge less exact, not more.
- **The language rule in code (`language.py`, the default since then).** The model grades the
  content with judge-v1; code finds the language of the answer's own words (function words
  such as "the, is" against "ve, için", without source markers and quotations) and caps a
  right answer in another language at `partial`. On the sheet it found the nine answers in
  English to Turkish questions and no other. Kappa on right or not rose to 0.70, but the lower
  end of the interval, 0.48, is still below 0.6: **the judge stays a second metric next to the
  answer keys.** The rule was written while looking at this sheet, so 0.70 is a development
  figure; the next sheet, of new answers, is the test.
- **The judge is not repeatable to the last verdict.** At temperature 0 two of 50 verdicts
  changed between two runs of the same judge-v1 (belediye-04 and tuketici-07, both to
  `incorrect` for "adds information"). Ollama on a GPU is not bit-for-bit deterministic. Two
  in 50 is small next to the interval of kappa, but it is why a judged file is kept and
  compared, not run again.

## Consequences

- Kappa, not the share of agreement: when nearly every answer is right, two raters who both
  say "correct" to everything agree on 90% by chance alone.
- 50 answers give a wide interval of kappa. The rule takes the lower end, so a small sheet errs
  on the side of not trusting the judge.
- A new judge prompt or model needs a new calibration: the result belongs to the pair.
