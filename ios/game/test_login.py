import unittest

import ios_game_login as login


class SignInTests(unittest.TestCase):

    def test_reprompts_with_the_websites_reason_until_accepted(self):
        answers = iter([
            {"action": "register"},
            {"action": "login", "username": " jack ", "password": ""},
            {"action": "login", "username": "jack", "password": "wrong"},
            {"action": "login", "username": "jack", "password": "right"},
        ])
        messages, opened, posts = [], [], []

        def prompt(message, username):
            messages.append((message, username))
            return next(answers)

        def post(username, password):
            posts.append((username, password))
            if password == "wrong":
                return {"success": False, "reason": "That username or password is incorrect."}
            return {"success": True, "username": "jack", "token": "play-token"}

        reply = login.sign_in(prompt, post, opened.append, "https://site/account/register", "saved")
        self.assertEqual(reply["token"], "play-token")
        self.assertEqual(opened, ["https://site/account/register"])
        self.assertEqual(posts, [("jack", "wrong"), ("jack", "right")])
        self.assertEqual(messages[0], (login.WELCOME, "saved"))
        self.assertEqual(messages[2][0], "Enter your username and password.")
        self.assertEqual(messages[3], ("That username or password is incorrect.", "jack"))

    def test_network_failure_asks_again(self):
        answers = iter([{"action": "login", "username": "jack", "password": "pw"}] * 2)
        messages = []
        calls = iter([OSError("offline"), {"success": True, "username": "jack", "token": "t"}])

        def post(username, password):
            result = next(calls)
            if isinstance(result, Exception):
                raise result
            return result

        login.sign_in(lambda message, username: messages.append(message) or next(answers),
                      post, lambda url: None, "")
        self.assertIn("Could not reach", messages[1])


class UpdateTests(unittest.TestCase):
    INSTALL = "itms-services://?action=download-manifest&url=x"
    PAGE = "https://www.piratesclassic.online/ios"

    def run_check(self, info, choices, version="1.0.0"):
        alerts, opened = [], []
        choices = iter(choices)

        def alert(title, message, buttons):
            alerts.append((title, buttons))
            return next(choices)

        result = []
        try:
            login.check_for_update(lambda: info, alert, opened.append, version)
            result.append("returned")
        except StopIteration:
            result.append("blocked")
        return alerts, opened, result[0]

    def test_up_to_date_or_unreachable_keeps_playing_silently(self):
        for info in ({"version": "1.0.0", "installUrl": self.INSTALL, "pageUrl": self.PAGE},
                     {"version": "", "installUrl": ""}):
            self.assertEqual(self.run_check(info, []), ([], [], "returned"))
        login.check_for_update(lambda: (_ for _ in ()).throw(OSError()), None, None, "1.0.0")

    def test_newer_build_is_offered_and_can_wait(self):
        info = {"version": "1.0.2", "minimumVersion": "1.0.0", "installUrl": self.INSTALL,
                "pageUrl": self.PAGE}
        self.assertEqual(self.run_check(info, [1]), ([("Update Available", ["Update", "Later"])], [], "returned"))
        alerts, opened, result = self.run_check(info, [0])
        self.assertEqual((opened, result), ([self.PAGE], "returned"))

    def test_below_minimum_never_lets_the_game_start(self):
        info = {"version": "1.2.0", "minimumVersion": "1.1.0", "installUrl": self.INSTALL,
                "pageUrl": self.PAGE}
        alerts, opened, result = self.run_check(info, [0, 0])
        self.assertEqual(result, "blocked")
        self.assertEqual(alerts[0], ("Update Required", ["Update"]))
        self.assertEqual(opened, [self.PAGE, self.PAGE])


if __name__ == "__main__":
    unittest.main()
