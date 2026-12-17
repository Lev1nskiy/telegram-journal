"""Dynamic 2.5.7.1 security regression suite (>=150 synthetic scenarios)."""
from __future__ import annotations

import re
import unittest

from qa import security_2571_cases as _cases


def _slug(category, index, name):
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_")[:90] or "case"
    prefix = re.sub(r"[^A-Za-z0-9_]+", "_", category).strip("_")[:35]
    return f"test_{prefix}_{index:04d}_{safe}"


def _build_classes():
    categories = _cases.all_cases()
    for category, scenarios in categories.items():
        attributes = {}
        for index, (slug, function) in enumerate(scenarios, 1):
            def test(self, function=function):
                function()
            test.__name__ = _slug(category, index, slug)
            test.__doc__ = f"2.5.7.1 synthetic security scenario: {category}/{slug}"
            attributes[test.__name__] = test
        class_name = "Sec2571_" + "".join(
            part.capitalize() for part in re.split(r"[^A-Za-z0-9]+", category) if part)
        globals()[class_name] = type(class_name, (unittest.TestCase,), attributes)


_build_classes()


if __name__ == "__main__":
    unittest.main()
