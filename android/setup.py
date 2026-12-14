"""Panda3D Android renderer smoke APK packaging configuration."""

import os
from pathlib import Path

from setuptools import setup

ROOT = Path(__file__).resolve().parent

setup(
    name='pirates-online-classic-android-smoke',
    version='0.1.0',
    options={
        'build_apps': {
            'application_id': 'online.piratesclassic.androiddev',
            'android_version_code': 1,
            'android_min_sdk_version': 26,
            'android_target_sdk_version': 36,
            'android_abis': ['arm64-v8a'],
            'android_manifest_file': str(ROOT / 'AndroidManifest.xml'),
            'gui_apps': {'poc_android_smoke': str(ROOT / 'smoke.py')},
            'platforms': ['android'],
            'requirements_path': os.environ['POC_ANDROID_REQUIREMENTS_PATH'],
            'plugins': ['pandagles2', 'p3openal_audio'],
            'include_patterns': [str(ROOT / 'smoke.py')],
            'icons': {'*': str(ROOT / '../ios/game/AppIcon.png')},
            'extra_prc_data': '''
load-display pandagles2
aux-display pandagles
audio-library-name p3openal_audio
''',
        },
    },
    classifiers=['Topic :: Games/Entertainment'],
)
