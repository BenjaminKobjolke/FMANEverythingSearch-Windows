"""File commands on everything:// result rows.

A result row is a virtual url (everything:///<term>/<index>), so fman's own
copy, move, trash, delete and rename cannot act on it. These commands translate
the chosen rows to the real file urls first. Ported from JustSearch's
pane_results.py.
"""
import os
from typing import Optional

import fman
from fman import DirectoryPaneCommand, show_alert, show_prompt
from fman.url import as_url, splitscheme

from .filesystem import EverythingFS, get_everything_fs
from .settings import logger

RUN_ON_RESULTS_COMMAND = 'run_on_everything_results'
RENAME_RESULT_COMMAND = 'rename_everything_result'
FILE_ARGUMENT = {
    'move_to_trash': 'urls',
    'delete_permanently': 'urls',
    'move': 'files',
    'copy': 'files',
}


def is_results_pane(pane) -> bool:
    return splitscheme(pane.get_path())[0] == EverythingFS.scheme


def real_url(row: str) -> Optional[str]:
    """The file url behind a result row; None for the placeholder or a dropped row."""
    url = get_everything_fs().resolve(splitscheme(row)[1])
    return None if url.startswith(EverythingFS.scheme) else url


def _row_index(row: str) -> int:
    return int(row.rsplit('/', 1)[1])


class RunOnEverythingResults(DirectoryPaneCommand):
    def __call__(self, command: str) -> None:
        pairs = [(row, real_url(row)) for row in self.get_chosen_files()]
        pairs = [(row, url) for row, url in pairs if url is not None]
        if not pairs:
            return
        self.pane.run_command(command, {FILE_ARGUMENT[command]: [u for _, u in pairs]})
        _drop_missing(pairs)

    def is_visible(self) -> bool:
        return is_results_pane(self.pane)


def _drop_missing(pairs: list) -> None:
    for row, url in pairs:
        if fman.fs.exists(url):
            continue
        get_everything_fs().drop_item_at_index(_row_index(row))
        fman.fs.notify_file_removed(row)


class RenameEverythingResult(DirectoryPaneCommand):
    def __call__(self) -> None:
        row = self.pane.get_file_under_cursor()
        url = real_url(row) if row else None
        if url is None:
            return
        entry = get_everything_fs().get_item_at_index(_row_index(row))
        if entry is None:
            return
        old_path = entry['path']
        old_name = os.path.basename(old_path)
        is_dir = fman.fs.is_dir(url)
        end = len(old_name) if is_dir else len(os.path.splitext(old_name)[0])
        new_name, ok = show_prompt('Rename to:', old_name, 0, end)
        if not ok or not new_name or new_name == old_name:
            return
        if '/' in new_name or os.sep in new_name:
            show_alert('Use Move (F6) to move files.')
            return

        new_path = os.path.join(os.path.dirname(old_path), new_name)
        target_url = as_url(new_path)
        if fman.fs.exists(target_url) and not fman.fs.samefile(url, target_url):
            show_alert('%s already exists!' % new_name)
            return
        try:
            fman.fs.move(url, target_url)
        except OSError as error:
            show_alert('Could not rename %s to %s: %s' % (old_name, new_name, error))
            return
        logger.info(f"Renamed result {old_path} to {new_path}")

        entry['path'], entry['filename'] = new_path, new_name
        fman.fs.notify_file_changed(row)
        if is_dir:
            _rename_children(
                get_everything_fs().cached_results(), row, old_path, new_path
            )

    def is_visible(self) -> bool:
        return is_results_pane(self.pane)


def _rename_children(results: list, row: str, old_path: str, new_path: str) -> None:
    """Hits inside a renamed folder get the new path prefix (same as JustSearch)."""
    prefix = old_path + os.sep
    row_base = row.rsplit('/', 1)[0]
    for index, entry in enumerate(results):
        if entry is not None and entry['path'].startswith(prefix):
            entry['path'] = new_path + entry['path'][len(old_path):]
            fman.fs.notify_file_changed(row_base + '/' + str(index))
