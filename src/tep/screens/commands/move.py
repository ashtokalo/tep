"""Command: move"""

from tep.screens.commands._move_common import run_move_or_copy


def run(ctx, cmd, args):
    return run_move_or_copy(ctx, cmd, args, copy_only=False)
