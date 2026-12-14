# Copyright 2016-2017 Versada <https://versada.eu/>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
import os

from odoo.tests import TransactionCase

from .. import logutils


class TestOdooCookieSanitizer(TransactionCase):
    def test_cookie_as_string(self):
        data = {
            "request": {
                "cookies": "website_lang=en_us;"
                "session_id=hello;"
                "Session_ID=hello;"
                "foo=bar"
            }
        }

        proc = logutils.SanitizeOdooCookiesProcessor()
        result = proc.process(data)

        self.assertTrue("request" in result)
        http = result["request"]
        self.assertEqual(
            http["cookies"],
            f"website_lang=en_us;session_id={proc.MASK};Session_ID={proc.MASK};foo=bar",
        )

    def test_cookie_as_string_with_partials(self):
        data = {"request": {"cookies": "website_lang=en_us;session_id;foo=bar"}}

        proc = logutils.SanitizeOdooCookiesProcessor()
        result = proc.process(data)

        self.assertTrue("request" in result)
        http = result["request"]
        self.assertEqual(
            http["cookies"],
            "website_lang=en_us;session_id;foo=bar",
        )

    def test_cookie_header(self):
        data = {
            "request": {
                "headers": {
                    "Cookie": "foo=bar;"
                    "session_id=hello;"
                    "Session_ID=hello;"
                    "a_session_id_here=hello"
                }
            }
        }

        proc = logutils.SanitizeOdooCookiesProcessor()
        result = proc.process(data)

        self.assertTrue("request" in result)
        http = result["request"]
        self.assertEqual(
            http["headers"]["Cookie"],
            "foo=bar;"
            f"session_id={proc.MASK};"
            f"Session_ID={proc.MASK};"
            f"a_session_id_here={proc.MASK}",
        )

    def test_headers_keep_password_keys(self):
        """The cookie sanitizer masks what the password sanitizer does, and the
        client's address."""
        data = {
            "request": {
                "headers": {
                    "Authorization": "Bearer an-api-key",
                    "X-Forwarded-For": "203.0.113.9",
                    "X-Real-Ip": "203.0.113.9",
                    "Host": "example.com",
                },
                "env": {"REMOTE_ADDR": "203.0.113.9", "SERVER_PORT": "443"},
            }
        }

        proc = logutils.SanitizeOdooCookiesProcessor()
        http = proc.process(data)["request"]
        self.assertEqual(
            http["headers"],
            {
                "Authorization": proc.MASK,
                "X-Forwarded-For": proc.MASK,
                "X-Real-Ip": proc.MASK,
                "Host": "example.com",
            },
        )
        self.assertEqual(http["env"], {"REMOTE_ADDR": proc.MASK, "SERVER_PORT": "443"})

    def test_extra_context_inside_rpc_dispatch(self):
        """Odoo 20's dispatch_rpc binds the request to None: no context, no
        error."""
        self.assertEqual(logutils.get_extra_context(None), {})

    def test_git_sha_failure(self):
        with self.assertRaises(logutils.InvalidGitRepository):
            # Assume this test file is not in the repo root
            logutils.fetch_git_sha(os.path.dirname(__file__))
