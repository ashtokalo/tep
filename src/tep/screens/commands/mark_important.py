"""Command: mark-important"""

from tep.screens.commands._mark_common import mark_messages


def run(ctx, cmd, args):
    return mark_messages(ctx, args, field="flagged", value=True,
                         verb="важное", action="batch_set_flagged", flagged=True)
