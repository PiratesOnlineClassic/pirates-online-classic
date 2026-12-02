import os
import sys


OPTIONS_FILENAMES = {
    'game_options.txt',
    'last_working_options.txt',
    'p_working_options.txt',
}


def options_file_path(file_path, platform=None, home=None):
    if platform is None:
        platform = sys.platform
    filename = os.path.basename(file_path)
    if platform != 'ios' or filename not in OPTIONS_FILENAMES:
        return file_path

    if home is None:
        home = os.environ.get('HOME')
    if not home or not os.path.isabs(home):
        raise OSError('Cannot save game options: iOS sandbox HOME is unavailable')

    return os.path.join(home, 'Library', 'Application Support',
                        'PiratesOnlineClassic', filename)


def prepare_options_file_path(file_path, platform=None, home=None):
    if platform is None:
        platform = sys.platform
    path = options_file_path(file_path, platform, home)
    if platform == 'ios' and os.path.basename(file_path) in OPTIONS_FILENAMES:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    return path
