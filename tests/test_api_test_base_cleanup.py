"""The shared web-test bases restore process state however a test ends."""

import os
import unittest
from unittest.mock import patch

from emhass import api_auth, browser_guard, web_server

from . import api_auth_support, test_api_auth, test_browser_guard

MARKER = "EMHASS_TEST_LEFTOVER"


def _state():
    return (
        dict(os.environ),
        id(web_server.emhass_conf),  # the same object, not an equal copy
        web_server._action_call_unlocked,
        api_auth.FAILED_LOGIN_DELAY_S,
        dict(api_auth._state),
        dict(browser_guard._options),
        dict(browser_guard._refusals),
    )


class TestBasesRestoreState(unittest.TestCase):
    def assert_restored(self, base, has_folder=True):
        for stage in ("passes", "test fails", "set-up fails"):
            api_auth.reset()
            # the outer patches keep a leak in one stage from hiding one in the next
            with (
                self.subTest(base=base.__name__, stage=stage),
                patch.dict(os.environ),
                patch.dict(browser_guard._options, {"EARLIER": "1"}, clear=True),
                patch.dict(browser_guard._refusals),
            ):
                folders = []

                class Case(base):
                    async def asyncSetUp(self, stage=stage, folders=folders):
                        await super().asyncSetUp()
                        os.environ[MARKER] = "1"
                        # a base with a data folder also has a token to undo
                        if hasattr(self, "dir"):
                            folders.append(self.dir)
                        if has_folder:
                            api_auth._state.update(loaded=True, token=MARKER)
                        if isinstance(self, test_browser_guard.GuardBase):
                            browser_guard._options[MARKER] = "1"
                        guarded = (
                            test_browser_guard.GuardBase,
                            test_browser_guard.TestWebSocketHandshakes,
                        )
                        if isinstance(self, guarded):
                            browser_guard._refusals.update(count=1, since=1.0)
                        if stage == "set-up fails":
                            raise RuntimeError(stage)

                    async def runTest(self, stage=stage):
                        if stage == "test fails":
                            self.fail(stage)

                before = _state()
                result = unittest.TestResult()
                Case().run(result)
                self.assertEqual(result.testsRun, 1)
                self.assertEqual(len(result.failures), int(stage == "test fails"), result.failures)
                self.assertEqual(len(result.errors), int(stage == "set-up fails"), result.errors)
                self.assertEqual(_state(), before)
                self.assertEqual(len(folders), int(has_folder))
                for folder in folders:
                    self.assertFalse(folder.exists(), folder)

    def test_auth_support_base(self):
        self.assert_restored(api_auth_support.AuthSupportBase)

    def test_guard_base(self):
        self.assert_restored(test_browser_guard.GuardBase)

    def test_auth_test_base(self):
        self.assert_restored(test_api_auth.AuthTestBase)

    def test_web_socket_and_vary_bases(self):
        self.assert_restored(test_browser_guard.TestWebSocketHandshakes, has_folder=False)
        self.assert_restored(test_browser_guard.TestVaryIsMerged, has_folder=False)
