import io
import sys
import unittest
from unittest.mock import patch

from muse_drive.cli import build_parser, cmd_wizard
from muse_drive.wizard import ask_yes_no, verify_muse_auth


class _Tty(io.StringIO):
    def isatty(self):
        return True


class AskYesNoTest(unittest.TestCase):
    def test_auto_answers_without_prompting(self):
        with patch("builtins.input", side_effect=AssertionError("must not prompt")):
            self.assertTrue(ask_yes_no("q?", default=False, auto=True))
            self.assertFalse(ask_yes_no("q?", default=True, auto=False))

    def test_non_interactive_uses_default(self):
        with patch.object(sys, "stdin", io.StringIO("")):
            self.assertTrue(ask_yes_no("q?", default=True))
            self.assertFalse(ask_yes_no("q?", default=False))

    def test_empty_answer_uses_default(self):
        with patch.object(sys, "stdin", _Tty()), patch("builtins.input", return_value=""):
            self.assertTrue(ask_yes_no("q?", default=True))
            self.assertFalse(ask_yes_no("q?", default=False))

    def test_parses_yes_and_no(self):
        with patch.object(sys, "stdin", _Tty()), patch("builtins.input", return_value="y"):
            self.assertTrue(ask_yes_no("q?", default=False))
        with patch.object(sys, "stdin", _Tty()), patch("builtins.input", return_value="nope"):
            self.assertFalse(ask_yes_no("q?", default=True))


class VerifyAuthTest(unittest.TestCase):
    def test_missing_cookies_file_returns_false(self):
        with patch(
            "muse_drive.wizard.find_cookies_path",
            side_effect=FileNotFoundError("no cookies"),
        ):
            self.assertFalse(verify_muse_auth())


class WizardParserTest(unittest.TestCase):
    def test_wizard_subcommand_registered(self):
        args = build_parser().parse_args(["wizard"])
        self.assertIs(args.func, cmd_wizard)
        self.assertIsNone(args.target)
        self.assertIsNone(args.backup_dest)
        self.assertFalse(args.yes)

    def test_setup_alias(self):
        args = build_parser().parse_args(["setup", "Z:", "--yes"])
        self.assertIs(args.func, cmd_wizard)
        self.assertEqual(args.target, "Z:")
        self.assertTrue(args.yes)


if __name__ == "__main__":
    unittest.main()
