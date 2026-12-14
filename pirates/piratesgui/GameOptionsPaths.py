import os

from pirates.piratesgui import MobilePlatform


OPTIONS_FILENAMES = {
    'game_options.txt',
    'last_working_options.txt',
    'p_working_options.txt',
}


def options_file_path(file_path, platform=None, home=None):
    filename = os.path.basename(file_path)
    if not MobilePlatform.isMobile(platform) or filename not in OPTIONS_FILENAMES:
        return file_path

    if home is None:
        if MobilePlatform.isAndroid(platform):
            home = os.environ.get('POC_ANDROID_FILES_DIR')
        else:
            home = os.environ.get('HOME')
    if not home or not os.path.isabs(home):
        raise OSError('Cannot save game options: mobile private storage is unavailable')

    if MobilePlatform.isAndroid(platform):
        return os.path.join(home, 'PiratesOnlineClassic', filename)
    return os.path.join(home, 'Library', 'Application Support',
                        'PiratesOnlineClassic', filename)


def prepare_options_file_path(file_path, platform=None, home=None):
    path = options_file_path(file_path, platform, home)
    if MobilePlatform.isMobile(platform) and os.path.basename(file_path) in OPTIONS_FILENAMES:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    return path
