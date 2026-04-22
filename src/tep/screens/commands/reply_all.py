"""Command: reply-all"""

from tep.screens.commands._reply_common import run_reply


def run(ctx, cmd, args):
    return run_reply(ctx, "reply-all", args)
