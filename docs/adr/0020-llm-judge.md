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
- The judge should be of another model family than the graded model: a model tends to rate its
  own way of writing higher. The command warns when a model grades its own answers.

## Results

Not measured yet. The sheet
[experiments/labels/mini-v2-llama3.jsonl](../../experiments/labels/mini-v2-llama3.jsonl) holds 50
answers of Llama 3 8B (with the search and with the oracle pages) and waits for a person's
labels.

## Consequences

- Kappa, not the share of agreement: when nearly every answer is right, two raters who both
  say "correct" to everything agree on 90% by chance alone.
- 50 answers give a wide interval of kappa. The rule takes the lower end, so a small sheet errs
  on the side of not trusting the judge.
- A new judge prompt or model needs a new calibration: the result belongs to the pair.
