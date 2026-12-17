"""fman plugin entry points and public Everything API."""

from .settings import *  # noqa: F401,F403
from .core import *  # noqa: F401,F403
from .core import _call_with_timeout as _call_with_timeout
from .core import _is_placeholder as _is_placeholder
from .search import *  # noqa: F401,F403
from .commands import Everything as Everything
from .commands import EverythingInThisFolder as EverythingInThisFolder
from .commands import EverythingLive as EverythingLive
from .commands import _set_everything_path as _set_everything_path
from .filesystem import EverythingFS as EverythingFS
from .filesystem import get_everything_fs as get_everything_fs
from .columns import DateModified as DateModified
from .columns import Name as Name
from .columns import Path as Path
from .columns import Size as Size
from .listener import EverythingOpenListener as EverythingOpenListener
from .live import LiveSearch as LiveSearch
from .result_commands import RenameEverythingResult as RenameEverythingResult
from .result_commands import RunOnEverythingResults as RunOnEverythingResults

from fman import show_alert as show_alert
from fman import show_prompt as show_prompt
from fman import show_quicksearch as show_quicksearch
import fman as _fman

# An older fman++ has no search window that stays open; it gets the popup.
show_search_window = getattr(_fman, 'show_quicksearch_window', show_quicksearch)
