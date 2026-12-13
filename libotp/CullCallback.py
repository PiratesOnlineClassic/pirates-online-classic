"""Run Python cull callbacks without leaking exceptions into Panda3D.

If an exception escapes a PythonCallbackObject, Panda3D prints it and leaves it
pending while the cull traversal carries on.  The callbacks which run after it
then fail to find inherited methods (e.g. "'NametagFloat2d' object has no
attribute 'isGroupManaged'"), and that bogus AttributeError replaces the real
error.  So catch the exception here, and raise it again from a task once the
traversal is over.
"""

from direct.task.TaskManagerGlobal import taskMgr
from panda3d.core import PythonCallbackObject

_RAISE_TASK_NAME = 'raise-cull-callback-error'


def _raiseError(error):
    raise error


def makeCullCallback(function):
    def cullCallback(*args):
        try:
            function(*args)
        except Exception as error:
            # A broken callback fails every frame; only the first error matters.
            if not taskMgr.hasTaskNamed(_RAISE_TASK_NAME):
                taskMgr.add(_raiseError, _RAISE_TASK_NAME, extraArgs=[error])

    return PythonCallbackObject(cullCallback)
