from __future__ import annotations

import unittest
from typing import ClassVar
from unittest import mock

from ram_app import sessions as sess

TASKLIST = '''"RobloxPlayerBeta.exe","4242","Console","1","812,345 K"
"chrome.exe","1111","Console","1","120,000 K"
"RobloxPlayerLauncher.exe","5150","Console","1","24,512 K"
INFO: No tasks are running which match the specified criteria.
'''

PS_OUTPUT = """  900 01:02:03 402122 /opt/roblox/RobloxPlayerBeta --app
  901 00:10 1024 /usr/bin/bash
 1000 00:00:05 2048 /home/u/RobloxPlayerLauncher
"""


class FilterTests(unittest.TestCase):
    def test_roblox_images_are_recognised(self):
        for text in ("RobloxPlayerBeta.exe", "/opt/roblox/robloxplayerbeta",
                     "RobloxPlayerLauncher.exe", "C:\\x\\RobloxPlayerBeta.exe"):
            self.assertTrue(sess.is_roblox_process(text), text)

    def test_other_processes_are_ignored(self):
        for text in ("chrome.exe", "RobloxStudioBeta.exe", "", "notroblox.exe"):
            self.assertFalse(sess.is_roblox_process(text), text)


class TasklistTests(unittest.TestCase):
    def test_only_roblox_rows_are_kept(self):
        rows = sess.parse_tasklist_csv(TASKLIST)
        self.assertEqual([row.pid for row in rows], [4242, 5150])
        self.assertEqual(rows[0].image, "RobloxPlayerBeta.exe")

    def test_memory_is_parsed_from_the_k_column(self):
        rows = sess.parse_tasklist_csv(TASKLIST)
        self.assertEqual(rows[0].memory_kb, 812345)
        self.assertEqual(rows[1].memory_kb, 24512)

    def test_header_and_info_lines_are_skipped(self):
        text = '"Image Name","PID","Session Name","Session#","Mem Usage"\n' + TASKLIST
        self.assertEqual(len(sess.parse_tasklist_csv(text)), 2)

    def test_bad_pid_is_dropped(self):
        text = '"RobloxPlayerBeta.exe","not-a-pid","Console","1","1 K"\n'
        self.assertEqual(sess.parse_tasklist_csv(text), [])

    def test_empty_output(self):
        self.assertEqual(sess.parse_tasklist_csv(""), [])


class PsTests(unittest.TestCase):
    def test_roblox_rows_only(self):
        rows = sess.parse_ps_output(PS_OUTPUT)
        self.assertEqual([row.pid for row in rows], [900, 1000])
        self.assertEqual(rows[0].elapsed, "01:02:03")
        self.assertEqual(rows[0].memory_kb, 402122)

    def test_short_lines_do_not_crash(self):
        self.assertEqual(sess.parse_ps_output("123 00:01\n"), [])


class MatchTests(unittest.TestCase):
    ACCOUNTS: ClassVar[list] = [
        {"id": "a1", "label": "Main", "last_pid": 4242},
        {"id": "a2", "label": "Alt", "last_pid": 999999},
        {"id": "a3", "label": "NoPid"},
    ]

    def test_pid_matching_and_order(self):
        processes = [sess.RobloxProcess(pid=5150), sess.RobloxProcess(pid=4242)]
        rows = sess.match_processes(processes, self.ACCOUNTS)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].account_id, "a1")
        self.assertEqual(rows[0].name, "Main")
        self.assertEqual(rows[0].matched_by, "pid")
        self.assertFalse(rows[1].matched)
        self.assertEqual(rows[1].account_id, "")

    def test_stale_pid_does_not_match_a_new_process(self):
        rows = sess.match_processes([sess.RobloxProcess(pid=777)], self.ACCOUNTS)
        self.assertFalse(rows[0].matched)

    def test_account_without_pid_is_never_guessed(self):
        rows = sess.match_processes([sess.RobloxProcess(pid=4242)], self.ACCOUNTS)
        matched_ids = {row.account_id for row in rows if row.matched}
        self.assertEqual(matched_ids, {"a1"})

    def test_summary(self):
        rows = sess.match_processes(
            [sess.RobloxProcess(pid=4242, memory_kb=2048), sess.RobloxProcess(pid=1)],
            self.ACCOUNTS,
        )
        summary = sess.summarize(rows)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["matched"], 1)
        self.assertEqual(summary["unmatched"], 1)
        self.assertEqual(summary["memory_kb"], 2048)

    def test_empty_inputs(self):
        self.assertEqual(sess.match_processes([], self.ACCOUNTS), [])
        self.assertEqual(sess.summarize([])["total"], 0)


class FormatTests(unittest.TestCase):
    def test_memory_units(self):
        self.assertEqual(sess.format_memory(512), "512 KB")
        self.assertEqual(sess.format_memory(2048), "2 MB")
        self.assertEqual(sess.format_memory(3 * 1024 * 1024), "3.0 GB")
        self.assertEqual(sess.format_memory(0), "0 KB")

    def test_process_title_falls_back_to_pid(self):
        self.assertEqual(sess.RobloxProcess(pid=5).title, "pid 5")


class CommandTests(unittest.TestCase):
    def test_windows_kill_targets_one_pid(self):
        self.assertEqual(
            sess.kill_command(4242, "win32"),
            ["taskkill", "/PID", "4242", "/F", "/T"],
        )

    def test_posix_kill_targets_one_pid(self):
        self.assertEqual(sess.kill_command(4242, "linux"), ["kill", "-TERM", "4242"])

    def test_list_command_per_platform(self):
        self.assertEqual(sess.process_list_command("win32")[:2], ["tasklist", "/fo"])
        self.assertEqual(sess.process_list_command("linux")[0], "ps")

    def test_parse_process_output_dispatches(self):
        self.assertEqual(len(sess.parse_process_output(TASKLIST, "win32")), 2)
        self.assertEqual(len(sess.parse_process_output(PS_OUTPUT, "linux")), 2)


class IOTests(unittest.TestCase):
    def test_listing_parses_runner_output(self):
        runner = mock.Mock(return_value=mock.Mock(stdout=TASKLIST, returncode=0))
        rows = sess.list_roblox_processes(runner=runner, platform="win32")
        self.assertEqual([row.pid for row in rows], [4242, 5150])

    def test_listing_failure_is_empty(self):
        runner = mock.Mock(side_effect=OSError("no tasklist"))
        self.assertEqual(sess.list_roblox_processes(runner=runner, platform="win32"), [])

    def test_terminate_success_and_failure(self):
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        self.assertEqual(sess.terminate(4242, runner=mock.Mock(return_value=ok), platform="win32")[0], True)
        bad = mock.Mock(returncode=5, stdout="", stderr="Access denied")
        ok_flag, message = sess.terminate(4242, runner=mock.Mock(return_value=bad), platform="win32")
        self.assertFalse(ok_flag)
        self.assertIn("Access denied", message)

    def test_terminate_rejects_a_bad_pid(self):
        self.assertFalse(sess.terminate(0)[0])
        self.assertFalse(sess.terminate("x")[0])

    def test_terminate_never_raises(self):
        runner = mock.Mock(side_effect=OSError("boom"))
        ok_flag, message = sess.terminate(4242, runner=runner, platform="win32")
        self.assertFalse(ok_flag)
        self.assertIn("boom", message)


if __name__ == "__main__":
    unittest.main()
