import unittest
from unittest.mock import Mock, patch
from ella_inbox import NO_MAILBOX, PROVIDERS, open_signup, signup_url


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.allow = Mock(return_value=True)
        self.opener = Mock(return_value=True)

    def test_exact_provider_addresses(self):
        self.assertEqual(PROVIDERS, ("Gmail","Outlook"))
        for provider, expected in [("Gmail","https://accounts.google.com/signup"),("Outlook","https://signup.live.com/")]:
            self.allow.reset_mock()
            self.opener.reset_mock()
            self.assertEqual(signup_url(provider), expected)
            result = open_signup(provider, authorize=self.allow, opener=self.opener)
            self.assertEqual(result.state, "requested")
            self.assertIn(NO_MAILBOX, result.message)
            self.allow.assert_called_once_with(provider, expected)
            self.opener.assert_called_once_with(expected)

    def test_decline_and_no_authorizer(self):
        for approve in (False, None, 1, "yes"):
            result = open_signup("Gmail", authorize=Mock(return_value=approve), opener=self.opener)
            self.assertEqual(result.state, "cancelled")
        self.assertEqual(open_signup("Gmail", authorize=None, opener=self.opener).state, "cancelled")
        self.opener.assert_not_called()

    def test_unknown_provider_refused(self):
        for provider in ("", "gmail", "Other", "https://evil.test", None):
            self.assertEqual(open_signup(provider, authorize=self.allow, opener=self.opener).state, "refused")
        self.allow.assert_not_called()
        self.opener.assert_not_called()

    def test_url_injection_refused_before_authorization(self):
        for url in ("http://accounts.google.com/signup",
                    "https://accounts.google.com.evil.test/signup",
                    "https://accounts.google.com@evil.test/signup",
                    "https://accounts.google.com/signup?next=https://evil.test",
                    "https://accounts.google.com/signup#extra",
                    "https://accounts.google.com:443/signup",
                    "https://signup.live.com/", "file:///tmp/fake"):
            self.assertEqual(open_signup("Gmail", url=url, authorize=self.allow,
                                        opener=self.opener).state, "refused")
        self.allow.assert_not_called()
        self.opener.assert_not_called()

    def test_authorization_exception_fails_closed(self):
        self.allow.side_effect=RuntimeError("do not expose local error")
        result = open_signup("Outlook", authorize=self.allow, opener=self.opener)
        self.assertEqual(result.state, "refused")
        self.assertNotIn("local error", result.message)
        self.opener.assert_not_called()

    def test_opener_failures_are_truthful(self):
        for value in (None, False, "success"):
            self.opener.return_value = value
            result=open_signup("Outlook", authorize=self.allow, opener=self.opener)
            self.assertEqual(result.state,"error")
            self.assertIn(NO_MAILBOX,result.message)
        self.opener.side_effect=RuntimeError("private browser error")
        result=open_signup("Outlook", authorize=self.allow, opener=self.opener)
        self.assertEqual(result.state,"error")
        self.assertNotIn("private browser error",result.message)

    def test_default_opener_called_once_after_approval(self):
        with patch("ella_inbox.webbrowser.open_new_tab",return_value=True) as browser:
            self.assertEqual(open_signup("Gmail",authorize=self.allow).state,"requested")
            browser.assert_called_once_with("https://accounts.google.com/signup")

    def test_import_and_render_have_no_open(self):
        # Mock Tk widget construction to verify blank chooser, no authorization
        # or browser operation on render; no actual desktop/browser attached.
        import ella_inbox
        with patch("ella_inbox.tk.Frame") as frame, patch("ella_inbox.tk.Label"), \
             patch("ella_inbox.tk.Radiobutton"), patch("ella_inbox.tk.Button") as button, \
             patch("ella_inbox.tk.StringVar") as variable, \
             patch("ella_inbox.webbrowser.open_new_tab") as browser:
            status = Mock()
            result = ella_inbox.build_inbox(Mock(),on_status=status,authorize=self.allow)
            self.assertIs(result,frame.return_value)
            self.assertEqual(variable.call_args_list[0].kwargs["value"],"")
            self.assertEqual(button.call_args.kwargs["state"],"disabled")
            self.allow.assert_not_called()
            browser.assert_not_called()
            status.assert_not_called()


    def test_explicit_perform_reports_typed_result_and_status(self):
        import ella_inbox
        with patch("ella_inbox.tk.Frame"), patch("ella_inbox.tk.Label"), \
             patch("ella_inbox.tk.Radiobutton"), patch("ella_inbox.tk.Button") as button, \
             patch("ella_inbox.tk.StringVar") as variable:
            variable.return_value.get.return_value = "Outlook"
            status = Mock()
            report = Mock()
            ella_inbox.build_inbox(Mock(), on_status=status, authorize=self.allow,
                                   opener=self.opener, on_result=report)
            report.assert_not_called()
            status.assert_not_called()
            button.call_args.kwargs["command"]()
            value=report.call_args.args[0]
            self.assertIsInstance(value, ella_inbox.SignupResult)
            self.assertEqual(value.state, "requested")
            status.assert_called_once_with(value.message)
            self.opener.assert_called_once_with("https://signup.live.com/")
            self.allow.return_value = False
            self.opener.reset_mock()
            button.call_args.kwargs["command"]()
            self.assertEqual(report.call_args.args[0].state,"cancelled")
            self.opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
