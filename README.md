# System Design Concepts

Hands-on practice for system design: each concept is a small Python challenge, solved level by level and checked by tests.

## Folder layout

Concepts are grouped by category (e.g. `Core System Design Concepts/`). Every concept folder looks like this:

```
<Concept>/
├── Notes.md          <- my explanation of the concept
├── challenge/
│   ├── template.py   <- the empty starting template (never edited)
│   └── solution.py   <- my implementation
└── tests/
    ├── conftest.py   <- shared helpers; points the tests at solution.py
    └── test_level<N>_<topic>.py
```

## How to work on a concept

1. Read `challenge/template.py`. The docstrings explain what each level must do.
2. Copy `template.py` to `solution.py` (if it doesn't exist yet) and implement it there.
3. Work level by level. Each level has its own test file.
4. Write up what I learned in `Notes.md`.

To start over, copy `template.py` to `solution.py` again.

## Running tests

Requires Python 3.10+ and `pytest` (`pip install pytest`). Standard library only otherwise.

From `<Concept>/tests/`:

```
pytest -v                               # all levels
pytest test_level1_<topic>.py -v        # one level
```

Or from `<Concept>/challenge/`:

```
python solution.py
```

## Levels

Each challenge builds up in difficulty:

- **Level 1:** the basic version
- **Middle levels:** smarter strategies, edge cases, failure handling
- **Last level:** thread safety / concurrency

Passing a concurrency test doesn't prove the code is thread-safe (Python's GIL hides most races), so those levels are also a design exercise.

## Playground

[`playground/index.html`](playground/index.html) is where you **learn** a concept. The concept folders are where you **build** it properly.

### Open it

Clone or download this repo, then double-click `playground/index.html`. It opens in your browser with nothing to install.

### Study flow for one concept (e.g. Load Balancers)

1. **Learn it in the playground.** Pick the pattern at the top (e.g. *Load balancer*).
   - Step through the animated diagram with ‹ and ›. The caption under it explains each step.
   - Read the **Learn** tab: what it is, when to use it, the AWS version, and what to watch out for.
2. **Check yourself.** Open the **Interview** tab and answer the question before you click "Show a strong answer". You can also take the quiz in the **Practise** section.
3. **Warm up with the small lab** (if the pattern has a **Build it** tab). It's a 10 to 20 minute exercise:
   write code in the browser, press **Run tests**, and open hints one at a time if you get stuck. Look at the solution only after you've tried.
4. **Do the full challenge in this repo.** Go to the concept folder (e.g. `Core System Design Concepts/Load Balancers/`) and follow [How to work on a concept](#how-to-work-on-a-concept).
   It's the same idea with more levels, edge cases and concurrency, and it's tested with pytest.
5. **Write it up** in the concept's `Notes.md`, in your own words.
6. Back in the playground, mark the pattern **Got it** or **Review later**, and see which **interview problems** use it (links at the top of the panel).

| Playground | Concept folder |
|---|---|
| Understand the idea quickly | Build a real version |
| Small lab, 1 file, runs in the browser | Multi-level challenge with pytest |
| Hints and solution included | No solution; you write it |

### Good to know

- It needs internet only for fonts, the code editor, and Python on the first lab run. Everything else works offline.
- Your progress, lab code and notes are saved **only in your browser**. To move them to another browser or device, use **Download backup** and **Restore from backup** in the *Your data* section.

## Concepts

| Category | Concept | Status |
|---|---|---|
| Core System Design Concepts | [Load Balancers](Core%20System%20Design%20Concepts/Load%20Balancers/) | ✅ all levels pass |
| Core System Design Concepts | [Caching](Core%20System%20Design%20Concepts/Caching/) | ✅ all levels pass |
