# Silence instead of punishment

This branch changes one thing: **what happens after a miss.**

```
dishbrain   hit  -> predictable stimulation
            miss -> unpredictable (random) stimulation

silence     hit  -> predictable stimulation
            miss -> nothing at all
```

`config.FEEDBACK` is set to `"silence"` here. Everything else — the arms, the
layout, the controls, the decodability probe — is identical to
`final-experiment`, so the two branches are directly comparable.

---

## Why this is worth a branch

Kagan et al. explain their result with the free energy principle: the culture
acts to make its sensory input predictable, so **unpredictable** stimulation
is the thing being avoided. Under that account the random burst after a miss
is not a punishment in the behaviourist sense. It is a dose of surprise, and
surprise is what the network is organising itself to minimise.

If that story is right, removing the random burst should remove most of the
learning signal. A miss would then differ from a hit only by the absence of a
reward, and the free energy account does not predict that absence alone drives
reorganisation.

If learning survives anyway, the free energy explanation is doing less work
than claimed, and something closer to ordinary reward-based plasticity is
enough.

Either outcome is informative, which is what makes it worth running rather
than arguing about.

**Prediction to write down before the run:** under `silence`, separation from
the `silent` control should be smaller than under `dishbrain`. Commit to that
in advance so the result cannot be reinterpreted afterwards.

---

## Why Pong rather than CartPole

Worth being explicit, because the obvious instinct is to keep CartPole.

**CartPole has no mid-episode bad event.** The only failure is the pole going
past 12 degrees, and that *ends the episode*. So "withhold structured input
when the game goes badly" has nothing to attach to: by the time things have
gone badly, there is no episode left to withhold anything from. You would have
to invent a threshold — say, angle past some fraction of the limit — and then
the whole comparison rests on an arbitrary number nobody can defend.

**Pong has a discrete, mid-rally bad event.** A miss happens, it is
unambiguous, play continues afterwards, and there is a well-defined window
immediately following it in which to deliver nothing. That window is the
manipulation.

Two further reasons:

- Keeping both branches on the same game means the only difference between
  them is the feedback rule. Change the game as well and the comparison is
  confounded.
- The free energy account is about the input stream the culture receives.
  Pong's hit/miss gives a clean boundary between "the input continued as
  expected" and "the input stopped". CartPole's slow drift into failure does
  not.

So: Pong, and it is a better test here than CartPole would be.

---

## Running the comparison

```bash
# the two feedback schemes, same arm, same culture
python run_feedback_comparison.py culture3 --arm spatial --backend sim --games 10
```

Or one at a time, setting `config.FEEDBACK` yourself:

```bash
python run_pong.py c3_silence --arm spatial --backend sim --games 10
```

The comparison script rotates which scheme goes first, because a culture that
has already been stimulated for twenty minutes is not the same preparation as
a fresh one.

---

## What to watch for

**The silence condition is quieter.** Fewer total pulses reach the cells,
because misses deliver nothing. That is the manipulation, but it also means
the two schemes are **not dose-matched**, and a difference in outcome could be
a difference in total stimulation rather than in contingency.

`run_feedback_comparison.py` reports total delivered pulses for each scheme so
the size of that confound is visible rather than assumed away. If it turns out
large, the honest fix is a third condition: silence after a miss, plus an
equal number of pulses delivered at a random *unrelated* time, so dose matches
and only the contingency differs.

That third arm is not implemented here. It is the obvious follow-up if the
first comparison shows anything.
