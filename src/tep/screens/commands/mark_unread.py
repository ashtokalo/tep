"""Command: mark-unread"""

from tep.i18n import _
from tep.screens.commands._mark_common import mark_messages


def run(ctx, cmd, args):
    return mark_messages(ctx, args, field="unread", value=True,
                         verb=_("unread"), action="batch_set_seen", seen=False)
