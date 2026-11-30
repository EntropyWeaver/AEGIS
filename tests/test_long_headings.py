import unittest
from importlib.util import find_spec

if find_spec("langgraph") is not None:
    from examples.run_long_headings import _pairs, extract_headings


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class LongHeadingTests(unittest.TestCase):
    def test_numbered_body_headings_keep_parent_and_disambiguate_repeated_titles(self):
        headings = extract_headings(
            "   1.1.  Overview ........... 4\n1.  Syntax\n1.1.  Overview\n2.  Legacy\n2.1.  Overview\n"
        )
        self.assertEqual(headings, {"1": "Syntax", "1.1": "Overview", "2": "Legacy", "2.1": "Overview"})
        pairs = {scope.concept: scope.section for scope in _pairs(headings, "rfc0", "Manual")}
        self.assertEqual(pairs, {"1 Syntax": "Manual", "1.1 Overview": "1 Syntax",
                                 "2 Legacy": "Manual", "2.1 Overview": "2 Legacy"})

    def test_incomplete_or_duplicate_structure_fails(self):
        for text in ("1.1.  Missing parent", "1.  First\n1.  Duplicate"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                extract_headings(text)
