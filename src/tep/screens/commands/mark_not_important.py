"""Command: mark-not-important"""

from tep.i18n import _
from tep.screens.commands._mark_common import mark_messages


def run(ctx, cmd, args):
    return mark_messages(ctx, args, field="flagged", value=False,
                         verb=_("not important"), action="batch_set_flagged", flagged=False)
