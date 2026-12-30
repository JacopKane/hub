This removes about 950 lines of code, texts and tests that nothing calls, loads or runs. hub works the same, and there is less to read when you look for what a part does. No part called `Answer.warn`, so dropping it leaves the context that hooks send to Claude Code as it was.

- As a developer, when I search the plugin for a function or a text file, I expect each hit to be something hub really calls or loads.

```mermaid
flowchart LR
  removed[Removed] --> lib["Library<br/>3 functions, Answer.warn"]
  removed --> parts["Parts<br/>1 constant, 1 import"]
  removed --> texts["Texts<br/>17 files, 2 roadmap words"]
  removed --> tests["Tests<br/>2 lab tests, 1 helper,<br/>1 manual script, 2 fixtures,<br/>2 names, 4 imports"]
```

*What went, per area of the repo.*

hubctl's old move code stays, because installs from before 0.20.1 still need it when they upgrade. `tests/lab/mock_api.py` stays, because `docs/media/record/record.sh` and `tests/test_mock_api.py` use it.

## To check it

1. Run `git grep -nw -e keep_only -e early_line -e private_id_of_process -e said_early -e answered_early -e doubles_question`. It prints nothing.
2. Run `python3 -m pytest -q -p no:cacheprovider`. Every scenario passes, except the timing scenario below, under load.

## How it was tested

At a2793a1a, before the version raise, the seven test files this change edits ran, plus `tests/test_mock_api.py`, `tests/test_feature_map.py`, `tests/test_text_limit.py`, `tests/test_doors.py` and `tests/test_setup_and_tuner.py`. The scrub scan and the commit check passed.

Five scenarios hit their time limit while the machine was under heavy load. Each passed when run on its own, one of them on the second try. Every other scenario passed, except the timing scenario below. The mod tests (`claude plugin test plugins/hub`) hit one time limit the same way, then passed in full on the next run.

One timing scenario, `test_first_run_on_a_work_laptop_scans_asks_at_most_three_questions_and_turns_on_the_starting_set`, fails because a step takes longer than one second. It fails the same way on main under load.

The full scenario suite did not run.

Score not run. The removed rule texts were never loaded, so no text a chat reads changed.
