"""0.1.6.4 terminal policy: background jobs and file writes need a card.

A command that leaves a process behind is not a bounded read, even when the
wrapped program only reads.  The classifier must see ``&``, ``nohup``,
``setsid``, ``caffeinate`` and ``disown``, while a quoted or escaped ``&``
inside a word stays an ordinary character.
"""

from __future__ import annotations

import pytest


READ_ONLY = (
    "ls",
    "pwd",
    "cat hosts",
    "cat hosts >/dev/null",
    "echo done > /dev/null",
    "echo done 2>&1",
    "ls &> /dev/null",
    "ls 2>&1 | head",
    "ls && pwd",
    "ls || pwd",
    # A quoted or escaped ampersand is an ordinary word, not a job.
    'echo "a & b"',
    "echo 'a & b'",
    r"echo a \& b",
    'echo "left && right"',
    # ``&>`` is a redirect that leaves the command in the foreground.
    "sleep 1 &>/dev/null",
)

MUTATING = (
    # A trailing ``&`` leaves the job running after the call returns.
    "nohup sleep 300 &",
    "cat hosts >/dev/null &",
    "sleep 300 &",
    "sleep 300&",
    "sleep 1 & disown",
    "ls & pwd",
    # Detaching / keep-awake wrappers are not bounded reads.
    "nohup sleep 300",
    "nohup cat hosts",
    "setsid sleep 300",
    "caffeinate -i sleep 100",
    "caffeinate -i ls",
    "env nohup cat hosts",
    "command nohup cat hosts",
    "/usr/bin/nohup cat hosts",
    "disown",
    # File writes, including zsh's explicit clobber.
    "echo hi > out.txt",
    "echo hi >> out.txt",
    "echo hi >| out.txt",
    "cat hosts > copy.txt",
    # Substitutions can do anything.
    'echo "$(date)"',
)


@pytest.mark.parametrize("command", READ_ONLY)
def test_bounded_foreground_reads_stay_read_only(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "read_only"


@pytest.mark.parametrize("command", MUTATING)
def test_background_and_writes_require_approval(command):
    from prism_core.terminal_policy import command_requires_approval

    assert command_requires_approval(command) is True


def test_a_quoted_ampersand_is_not_a_background_job():
    from prism_core.terminal_policy import is_read_only_command

    assert is_read_only_command('echo "a & b"') is True
    assert is_read_only_command("echo a \\& b") is True
    # The same ampersand outside quotes really does background.
    assert is_read_only_command("echo a & b") is False
