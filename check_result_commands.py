"""
Checks that copy, move, delete and rename act on the real files behind the
everything:// result rows. Called from check_everything.main() after the fman
stubs are in place.
"""
import os
import shutil
import sys
import tempfile
import types


def _pane(path, cursor=None, commands=None):
    return types.SimpleNamespace(
        get_path=lambda: path,
        get_file_under_cursor=lambda: cursor,
        run_command=lambda name, args: commands.append((name, args)),
    )


def _check_listener(e):
    listener = e.EverythingOpenListener()
    listener.pane = _pane('everything:///abc')
    for name in ('copy', 'move', 'move_to_trash', 'delete_permanently'):
        assert listener.on_command(name, {}) == \
            ('run_on_everything_results', {'command': name}), name
    assert listener.on_command('copy', {'files': ['x']}) is None
    assert listener.on_command('rename', {}) == ('rename_everything_result', {})
    listener.pane = _pane('file://C:/proj')
    assert listener.on_command('copy', {}) is None


def _check_run_on_results(e, results):
    fs_stub = sys.modules['fman.fs']
    commands = []
    rows = ['everything:///abc/0', 'everything:///abc/1',
            'everything:///abc/placeholder']
    cmd = e.RunOnEverythingResults()
    cmd.pane = _pane('everything:///abc', commands=commands)
    cmd.get_chosen_files = lambda: rows
    assert cmd.is_visible()

    cmd('copy')
    assert commands == [('copy', {'files': [results[0]['path'],
                                            results[1]['path']]})], commands
    assert fs_stub.removed == [], fs_stub.removed

    os.remove(results[0]['path'])
    cmd('move_to_trash')
    assert commands[-1][0] == 'move_to_trash' and len(commands[-1][1]['urls']) == 2
    assert e.EverythingFS._results_cache['abc'][1][0] is None
    listed = list(e.get_everything_fs().iterdir('/abc'))
    assert '/0' not in listed and '/1' in listed, listed
    assert fs_stub.removed == ['everything:///abc/0'], fs_stub.removed


def _check_rename(e, tmp, results):
    import everything.result_commands as rc
    fs_stub = sys.modules['fman.fs']
    alerts = []
    answer = ['renamed.txt']
    rc.show_prompt = lambda *a, **kw: (answer[0], True)
    rc.show_alert = alerts.append

    def rename(row):
        cmd = e.RenameEverythingResult()
        cmd.pane = _pane('everything:///abc', cursor=row)
        cmd()

    old_b = results[1]['path']
    rename('everything:///abc/1')
    new_b = os.path.join(tmp, 'renamed.txt')
    assert os.path.exists(new_b) and not os.path.exists(old_b)
    assert results[1]['path'] == new_b and results[1]['filename'] == 'renamed.txt'
    assert fs_stub.changed == ['everything:///abc/1'], fs_stub.changed

    fs_stub.changed.clear()
    answer[0] = 'newdir'
    rename('everything:///abc/2')
    assert results[2]['path'] == os.path.join(tmp, 'newdir'), results[2]
    assert results[3]['path'] == os.path.join(tmp, 'newdir', 'c.txt'), results[3]
    assert os.path.exists(results[3]['path'])
    assert sorted(fs_stub.changed) == ['everything:///abc/2',
                                       'everything:///abc/3'], fs_stub.changed

    answer[0] = 'x' + os.sep + 'y.txt'
    rename('everything:///abc/1')
    assert alerts == ['Use Move (F6) to move files.'], alerts
    assert os.path.exists(new_b)


def check(e):
    tmp = tempfile.mkdtemp()
    try:
        folder = os.path.join(tmp, 'dir')
        os.mkdir(folder)
        paths = [os.path.join(tmp, 'a.txt'), os.path.join(tmp, 'b.txt'), folder,
                 os.path.join(folder, 'c.txt')]
        for path in paths:
            if path != folder:
                open(path, 'w').close()
        results = [{'filename': os.path.basename(p), 'path': p, 'size': 0,
                    'date_modified': ''} for p in paths]
        e.EverythingFS._results_cache['abc'] = (len(results), results)
        e.EverythingFS._current_search_term = 'abc'

        _check_listener(e)
        _check_run_on_results(e, results)
        _check_rename(e, tmp, results)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        e.EverythingFS._results_cache.clear()
        e.EverythingFS._current_search_term = ''
