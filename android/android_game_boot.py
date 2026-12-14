"""Android entry point for the real Pirates Online Classic client.

Panda's ``android_main`` has already mounted the APK ``assets/`` tree read-only
at ``/android_asset`` and (patched engine) exported the app-private files
directory as ``POC_ANDROID_FILES_DIR`` before Python starts.  This boot:

1. resolves that writable directory (before any game configuration loads),
2. extracts the bundled ``resources/`` and ``config/`` asset trees into it on
   first run, recreating the desktop layout the game expects
   (``<game>/config`` beside ``<files>/resources/phase_*``),
3. installs the bundled CA file for strict TLS verification,
4. then runs the game's own ``build/client_main.py`` entry with the isolated
   development server baked in at packaging time (``android_client.json``).

No game logic lives here; movement/camera/UI stay in the shared Python code.
"""

import json
import os
import sys
import time
import traceback

# NOTE: certifi is imported lazily in main() (after panda3d.core).  A
# top-level import here runs before the deploy stub's extension-module
# import hook is ready and fails on libpy.math; the freezer still scans
# function-level imports, so certifi + cacert.pem ship in the APK.

ASSET_ROOT = '/android_asset'
EXTRACT_MARKER = '.poc-assets-extracted-v5'
CLIENT_JSON = 'config/android_client.json'


def log(message):
    print('POC_ANDROID_BOOT %s' % message, flush=True)


def files_dir():
    """App-private writable directory, resolved before the game starts."""
    candidates = []
    env = os.environ.get('POC_ANDROID_FILES_DIR')
    if env:
        candidates.append(env)
    # Stock (unpatched) engine fallback: the well-known per-package path.
    candidates.append('/data/user/0/online.piratesclassic.androiddev/files')
    candidates.append('/data/data/online.piratesclassic.androiddev/files')
    for candidate in candidates:
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, '.poc-write-probe')
            with open(probe, 'w') as stream:
                stream.write('ok')
            os.unlink(probe)
            return candidate
        except OSError:
            continue
    raise RuntimeError('No writable Android files directory found')


def extract_files(vfs, asset_prefix, relpaths, dst):
    """Copy manifest-listed asset files to a real directory.

    The Android asset VFS mount cannot list directories, so packaging
    ships an explicit file manifest (see prepare_game.py) and extraction
    reads each asset by path.
    """
    from panda3d.core import Filename

    count = 0
    for relpath in relpaths:
        src = asset_prefix.rstrip('/') + '/' + relpath
        data = vfs.readFile(Filename(src), True)
        if data is None:
            raise RuntimeError('Unreadable asset: %s' % src)
        target = os.path.join(dst, relpath)
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, 'wb') as stream:
            stream.write(data)
        count += 1
    return count


def read_asset_manifest(vfs):
    from panda3d.core import Filename

    raw = vfs.readFile(Filename(ASSET_ROOT + '/extract-manifest.json'), True)
    if raw is None:
        raise RuntimeError('Missing packaged extraction manifest')
    return json.loads(raw.decode('utf-8'))


def read_asset_json(vfs):
    from panda3d.core import Filename

    raw = vfs.readFile(Filename(ASSET_ROOT + '/' + CLIENT_JSON), True)
    if raw is None:
        raise RuntimeError('Missing packaged client config: %s' % CLIENT_JSON)
    return json.loads(raw.decode('utf-8'))


def main():
    start = time.time()
    os.environ.setdefault('POC_ANDROID', '1')
    root = files_dir()
    os.environ['POC_ANDROID_FILES_DIR'] = root
    game_dir = os.path.join(root, 'PiratesOnlineClassic')
    resources_dir = os.path.join(root, 'resources')
    for path in (game_dir, os.path.join(game_dir, 'config'),
                 os.path.join(game_dir, 'build'),
                 os.path.join(game_dir, 'logs'), resources_dir):
        os.makedirs(path, exist_ok=True)
    log('files_dir=%s game_dir=%s' % (root, game_dir))

    # Importing panda3d.core initialises Panda's VFS (assets already mounted
    # by android_main) without opening a window or loading game config.
    from panda3d.core import Filename, VirtualFileSystem

    import certifi  # noqa: F401  (freezer: ship certifi + cacert.pem asset)

    vfs = VirtualFileSystem.getGlobalPtr()
    client = read_asset_json(vfs)
    log('packaged client config server=%s username=%s'
        % (client.get('server'), client.get('username')))

    marker = os.path.join(resources_dir, EXTRACT_MARKER)
    if not os.path.isfile(marker):
        t0 = time.time()
        manifest = read_asset_manifest(vfs)
        n_resources = extract_files(
            vfs, ASSET_ROOT + '/resources', manifest['resources'],
            resources_dir)
        n_config = extract_files(
            vfs, ASSET_ROOT + '/config', manifest['config'],
            os.path.join(game_dir, 'config'))
        # DC files are loaded by relative path (dc-file astron/dclass/*.dc).
        n_dclass = extract_files(
            vfs, ASSET_ROOT + '/astron/dclass', manifest['dclass'],
            os.path.join(game_dir, 'astron', 'dclass'))
        with open(marker, 'w') as stream:
            stream.write('resources=%d config=%d dclass=%d\n'
                         % (n_resources, n_config, n_dclass))
        log('extracted %d resource, %d config and %d dclass files in %.1fs'
            % (n_resources, n_config, n_dclass, time.time() - t0))
    else:
        log('bundled resources already extracted')

    # Frozen builds run with __debug__ False, so resource lookups use
    # "phase_N/..." relative to the game dir instead of
    # "../resources/phase_N/...".  Symlink the phases into the game dir,
    # mirroring the desktop .mf mount at the game folder.
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
        link = os.path.join(game_dir, phase)
        target = os.path.join(resources_dir, phase)
        if os.path.islink(link) or not os.path.exists(link):
            if os.path.lexists(link):
                os.unlink(link)
            os.symlink(target, link)

    # personal.prc must exist and stay empty (writable game config slot).
    personal = os.path.join(game_dir, 'config', 'personal.prc')
    if not os.path.isfile(personal):
        open(personal, 'w').close()

    # Strict TLS: point Python/requests at the bundled Mozilla CA file
    # (certifi's cacert.pem is special-cased to the assets root by
    # bdist_apps), extracted to writable storage.  Verification stays ON.
    cacert_src = Filename(ASSET_ROOT + '/cacert.pem')
    if vfs.isRegularFile(cacert_src):
        cacert_dst = os.path.join(root, 'cacert.pem')
        if not os.path.isfile(cacert_dst):
            with open(cacert_dst, 'wb') as stream:
                stream.write(vfs.readFile(cacert_src, True))
        os.environ['SSL_CERT_FILE'] = cacert_dst
        os.environ['REQUESTS_CA_BUNDLE'] = cacert_dst
        # Frozen certifi has no readable package path for
        # importlib.resources; point where() at the extracted bundle.
        try:
            import certifi
            import certifi.core
            certifi.where = lambda: cacert_dst
            certifi.core.where = lambda: cacert_dst
        except Exception:
            traceback.print_exc()
        log('bundled CA file installed for verified TLS')

    os.environ['POC_USERNAME'] = client.get('username', 'android-dev')
    if client.get('server'):
        os.environ['POC_GAMESERVER'] = client['server']
    os.environ.setdefault('POC_GAME_DIR', game_dir)
    os.chdir(game_dir)
    # Panda's VFS has its own cwd, captured when the engine initialised
    # (before our chdir).  Relative VFS paths ("../resources/...",
    # "phase_2/etc/...") resolve against it, so point it at the game dir
    # exactly like the desktop launcher's working directory.
    vfs.chdir(Filename(game_dir))
    sys.path.insert(0, game_dir)

    # Load the GLES2 display module and create the default pipe up front:
    # on Android the plugin must be registered before ShowBase asks for a
    # pipe during PiratesBase construction.
    try:
        from panda3d.core import (ConfigVariableString,
                                  GraphicsPipeSelection, loadPrcFile,
                                  loadPrcFileData)
        loadPrcFileData('android-display', '''
load-display pandagles2
aux-display pandagles
notify-level-display info
notify-level-gles2 info
notify-level-androiddisplay info
notify-level-glgsg info
''')
        loadPrcFile('config/general.prc')
        selection = GraphicsPipeSelection.getGlobalPtr()
        pipe_types = selection.getNumPipeTypes()
        pipe_names = [selection.getPipeType(i).getName()
                      for i in range(pipe_types)]
        log('load-display=%r pipes=%r' % (
            ConfigVariableString('load-display', '').getValue(), pipe_names))
        pipe = selection.makeDefaultPipe()
        log('makeDefaultPipe -> %r' % (pipe,))
    except Exception:
        traceback.print_exc()

    # Compatibility shims: Panda's PythonUtil installs exceptionLogged /
    # printStack / profiled / traceFunctionCall only under __debug__, and
    # frozen apps run optimised (__debug__ False) while game code still
    # references them.  Install no-op debug helpers (boot-only; desktop
    # behaviour is unchanged).
    try:
        import builtins

        import direct.showbase.PythonUtil as python_util

        def _noop_decorator(append=True, **kwargs):
            def deco(fn):
                return fn
            return deco

        def _noop(*args, **kwargs):
            return None

        class _DummyStackTrace:
            def __init__(self, *args, **kwargs):
                pass

            def __str__(self):
                return ''

        def _decorator_factory(*args, **kwargs):
            def deco(fn):
                return fn
            return deco

        shims = {
            'exceptionLogged': _noop_decorator,
            'profiled': _noop_decorator,
            'printStack': _noop,
            'printReverseStack': _noop,
            'printVerboseStack': _noop,
            'traceFunctionCall': _noop,
            'traceParentCall': _noop,
            'stackEntryInfo': _noop,
            'lineInfo': _noop,
            'callerInfo': _noop,
            'lineTag': _noop,
            'quickProfile': _decorator_factory,
            'report': _decorator_factory,
            'StackTrace': _DummyStackTrace,
        }
        for name, fn in shims.items():
            if not hasattr(python_util, name):
                setattr(python_util, name, fn)
            if not hasattr(builtins, name):
                setattr(builtins, name, fn)
        log('installed frozen-debug compatibility shims')
    except Exception:
        traceback.print_exc()


    log('starting client_main (%.1fs elapsed)' % (time.time() - start))

    # FreezeTool's module finder scans client_main's own (function-level)
    # imports too, so the chain build.client_main -> PiratesStart -> game
    # modules is frozen without executing PiratesStart here.
    import build.client_main as client_main

    sys.argv = ['client_main.py', '--game-dir', game_dir,
                '--username', os.environ['POC_USERNAME']]
    if os.environ.get('POC_GAMESERVER'):
        sys.argv += ['--server', os.environ['POC_GAMESERVER']]
    return client_main.main()


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except BaseException:
        traceback.print_exc()
        # Also mirror the traceback into the writable log dir for adb pulls.
        try:
            root = os.environ.get('POC_ANDROID_FILES_DIR', '/tmp')
            path = os.path.join(root, 'PiratesOnlineClassic', 'logs',
                                'android-boot-crash.log')
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'a') as stream:
                traceback.print_exc(file=stream)
        except Exception:
            pass
        raise
