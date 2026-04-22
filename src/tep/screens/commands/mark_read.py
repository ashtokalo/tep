"""Command: mark-read"""

from tep.screens.commands._mark_common import mark_messages


def run(ctx, cmd, args):
    return mark_messages(ctx, args, field="unread", value=False,
                         verb="прочитано", action="batch_set_seen", seen=True)
