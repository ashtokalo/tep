"""CLI command: tep grep <pattern> [path]"""

from tep.cli.search import run_search


def run(config, connections, positional, page, page_size, output, preview):
    return run_search(config, connections, positional, page, page_size, output,
                      imap_only=False, cmd_name="grep")
