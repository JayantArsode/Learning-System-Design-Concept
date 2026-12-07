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

## Concepts

| Category | Concept | Status |
|---|---|---|
| Core System Design Concepts | [Load Balancers](Core%20System%20Design%20Concepts/Load%20Balancers/) | ✅ all levels pass |
