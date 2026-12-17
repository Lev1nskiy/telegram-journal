"""Phase II security regression suite for Telegram Journal 2.5.6.2.

Dynamic unittest binding over qa.security_phase2_cases.  Every scenario is a
separate test method so Windows/Linux regression counters and CI artifacts show
the real number of executed synthetic security cases.
"""
from __future__ import annotations

import re
import unittest

from qa import security_phase2_cases as _cases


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
            test.__doc__ = f"Phase II synthetic security scenario: {category}/{slug}"
            attributes[test.__name__] = test
        class_name = "Phase2_" + "".join(part.capitalize() for part in re.split(r"[^A-Za-z0-9]+", category) if part)
        globals()[class_name] = type(class_name, (unittest.TestCase,), attributes)


_build_classes()


if __name__ == "__main__":
    unittest.main()
